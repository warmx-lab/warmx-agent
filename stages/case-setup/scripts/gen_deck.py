#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
gen_deck.py  --  generate a valid warmx.inp from a PARTIAL spec, schema-driven.

Rules (all from warmx_inp_schema.yaml):
  * fill omitted SAFE_TO_DEFAULT parameters from the schema's documented defaults
  * NEVER silently default a PHYSICAL_HIGH_IMPACT parameter -- if a required one is
    missing, STOP and elicit it (exit 3, listing what the user must supply)
  * refuse a spec key that names no solver label (a stepping program refuses
    such a deck line)
  * emit a GOTCHA-compliant deck: keyword in col 1 / value in col 2, '#' comments
    only at col 1, NO blank lines, inline purpose comments
  * keep every record inside the reader's 30-field / 200-character split_line
    buffers BY CONSTRUCTION (issue #212): records are formatted by the shared
    gen_template.deck_record, whose inline comment is a short purpose statement
    (the untrimmed prose stays in warmx-inp-parameters.md), and the column-1
    header block is wrapped for readability (those lines are clamp-exempt)
  * lay the deck out for a human reader: a short case-description header (purpose,
    case type, domain, forcing, terrain, assimilation, key assumptions) followed by
    parameters GROUPED BY FUNCTIONAL FAMILY (shared with the catalog via FAMILIES),
    each group introduced by a '# --- TITLE ---' comment
  * self-validate the emitted deck with validate_deck on BOTH output paths --
    an invalid deck is neither written (-o) nor printed (stdout)

Input: a JSON spec -- either flat {"name": value, ...} or a case-spec.json with
       physical_decisions / mechanical_params. Mesh dims (Nx/Ny/Nz/i_grid/z0) are
       ordinary params here (the grid stage supplies them).

Usage:  gen_deck.py <spec.json> [-o warmx.inp]
Exit:   0 = written & valid ; 3 = missing high-impact (elicit) ; 1 = invalid ; 2 = usage/IO.
"""
import os, sys, json, re, shutil, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import schema_io
import validate_deck as vd
import model_io
# FAMILIES: the canonical functional grouping (shared with the catalog).
# by_tier: the audience-tier sub-blocks (and their headings) inside a family.
# deck_record: the clamp-safe record emitter (issue #212) -- the ONLY place a
# 'keyword value # annotation' line is formatted in this stage.
from gen_template import FAMILIES, by_tier, deck_record, uncategorized

# keys that are intake structure, not warmx.inp params ('report' is read by the run
# report alone: case-spec.md section 3.1; 'lower_boundary' by spec_check.py alone,
# section 3.2)
_NON_PARAM = {'physical_decisions', 'mechanical_params', 'excitation', 'background',
              'packages', 'forcing', 'schema_version', 'anchor_example',
              'target', 'provenance_audit', 'flags', 'confirmed', 'provenance',
              'internal_overrides', 'case_notes', 'report', 'lower_boundary'}

# The case-specific line a family banner may carry, in the ONE deck anatomy:
# '#   case note: <this case's note about this family>', written under the
# banner and above the first record.  deck_annotate.py preserves these when it
# rewrites a hand-authored deck; this constant is defined HERE so the generated
# path and the annotator share one spelling (deck_annotate imports it).
CASE_NOTE = '#   case note: '


def load_spec(path):
    """Return (flat_params, model_selection). Accepts the two-axis + packages
    shape (excitation[]/background/packages[]) and the case-spec.json
    physical_decisions/mechanical_params shape.

    `model` carries the intake selection plus two case-record fields the
    generator consumes directly: `internal_overrides` (the per-key rationale
    channel, issue #308) and `case_shaped`, which says whether this file is a
    CASE RECORD (physical_decisions / mechanical_params) or a flat parameter
    dict -- the rationale requirement applies to the former only, because a flat
    dict is a developer convenience with no record to carry a reason."""
    raw = json.load(open(path))
    flat = {}
    case_shaped = ('physical_decisions' in raw or 'mechanical_params' in raw)
    if case_shaped:
        for k, v in raw.get('physical_decisions', {}).items():
            flat[k] = v.get('value') if isinstance(v, dict) else v
        for k, v in raw.get('mechanical_params', {}).items():
            if k != 'provenance':
                flat[k] = v
    else:
        flat = {k: v for k, v in raw.items() if k not in _NON_PARAM}
    model = {'excitation': raw.get('excitation'), 'background': raw.get('background'),
             'packages': raw.get('packages'),
             'forcing': raw.get('forcing'), 'target': raw.get('target'),
             'internal_overrides': raw.get('internal_overrides') or {},
             'case_notes': raw.get('case_notes') or {},
             'case_shaped': case_shaped}
    return flat, model


def apply_model(flat, model):
    """Resolve the two axes + the packages overlay list into a flag overlay and
    merge it onto flat. Returns (flat, warnings, errors, overlay_keys).
    The overlay carries the fixed flags; the user supplies the physical selector
    values. An unknown package name is a model error (surfaced via the STOP block
    in main), and so is a `fixes` value that CONTRADICTS one the spec states --
    model_io.resolve refuses that pairing rather than overwriting the case record
    silently, so the merge below can only overwrite values the spec agrees with
    or never stated.

    `overlay_keys` is {flag: source-package} for every flag the CASE MODEL
    supplied, so the internal-tier note can attribute a model-supplied override
    to the posture that supplied it instead of to the case spec."""
    warnings, errors = [], []
    exc, bg, pkgs = model.get('excitation'), model.get('background'), model.get('packages')
    if exc is None and bg is None and pkgs is None:
        return flat, warnings, errors, {}       # no model block -> flat params only
    overlay, errs = model_io.resolve(exc, bg, flat, packages=pkgs, notes=warnings)
    # Each selected excitation's/package's selector value must be supplied (not
    # silently 0) -- but the RESOLVED image is what decides that, not the raw
    # spec: a posture that fixes a partner's selector (amr_wave_recipe fixes
    # amr_dynamic's amr_ind) supplies it, and demanding a restatement would put
    # one value in two places.
    errs = errs + model_io.missing_selectors(exc, flat, packages=pkgs, overlay=overlay)
    errors += errs
    if errs:
        return flat, warnings, errors, {}
    merged = dict(flat)
    merged.update(overlay)                       # overlay wins for the structural flags
    return merged, warnings, errors, _overlay_sources(overlay, pkgs)


def _overlay_sources(overlay, packages):
    """{flag: package-name} for the overlay flags a NAMED PACKAGE supplied.

    Only the packages axis is attributed: the excitation/background fixes are
    the case's own structure, while a package (and a posture in particular) is a
    bundle the case record names by intent, and that name is the provenance the
    note reports. Later names win, mirroring resolve()'s overlay order."""
    src = {}
    m = model_io.load_model()
    pk = m['axes'].get('packages', {})
    recs = dict(pk.get('options') or {})
    recs.update(pk.get('sub_options') or {})
    for name in (packages or []):
        rec = recs.get(name) or {}
        for f in (rec.get('fixes') or {}):
            if f in overlay:
                src[f] = name
        for grp in (rec.get('fixes_when') or []):
            for f in (grp.get('fixes') or {}):
                if f in overlay:
                    src[f] = name
    return src


PLACEHOLDER_RATIONALE = ('', 'tbd', 'todo', 'n/a', 'na', 'none', '?', '-', '--')

# The continuation marker deck_annotate.py writes beneath a record whose AUTHOR
# comment did not fit the reader's record buffers.  It is spelled here rather
# than imported because deck_annotate imports THIS module (the reverse import
# would be a cycle); tests/test_internal_overrides.py pins the two equal.
CONT_MARK = '#   '


def restates_default(name, value, P):
    """True when `value` is the schema default of `name` written another way,
    False when it differs, None when the two cannot be compared.

    An internal-tier key's DEFAULT is the certified value, so a record that
    states one is doing one of two different things: OVERRIDING that value, or
    PINNING it against a future default change.  Both are legitimate and both
    need a stated reason -- but they are not the same reason, and calling a
    restatement an override (i_hdr_stamp 2 IS the default) trains a reader to
    read the channel as boilerplate."""
    rec = P.get(vd.base_name(name), {})
    d = rec.get('default')
    if d is None or str(d).strip().upper() in ('', 'NONE'):
        return None
    try:
        return model_io._same_value(value, d)
    except Exception:
        return None


def _relation(key, values, P):
    """'restates' / 'overrides' / 'states' for the record's relation to the
    certified default ('states' when the two cannot be compared)."""
    if values is None or key not in values:
        return 'states'
    same = restates_default(key, values.get(key), P)
    return 'restates' if same is True else ('overrides' if same is False else 'states')


def internal_override_findings(named_internal, rationales, P, case_shaped=True,
                               values=None):
    """The internal-tier override audit, both directions, as STRUCTURED findings.

    ONE implementation of the policy, rendered by two gates: the generator
    (internal_override_errors below) and the intake gate
    (skill/warmx/scripts/spec_check.py), which formats the same findings in its
    own report vocabulary.  Duplicating the policy -- two placeholder
    vocabularies, two key-normalization rules, two directions -- is how the two
    gates on one artifact come to disagree.

    An internal-tier key is an implementation choice, a calibrated coefficient
    or a reproducibility instrument whose DEFAULT is the certified value, so a
    deck that sets one is departing from -- or deliberately pinning -- a
    certified default, and the case record has to say why
    (doc/source/developer/parameters.rst, audience tiers).  The audit requires
    (a) every internal-tier key the spec sets to carry a non-empty,
    non-placeholder rationale, and (b) every internal_overrides entry to name a
    key the spec actually sets and whose audience IS internal -- a stale entry
    is as misleading as a missing one.

    The requirement applies to a CASE RECORD (physical_decisions /
    mechanical_params).  A flat parameter dict has no record to carry a reason
    and is exempt from direction (a); an internal_overrides block written into
    one is still audited in direction (b), so a typo there is never silent.

    Returns a list of (kind, key, relation, detail) with kind in
    'missing' | 'placeholder' | 'not_internal' | 'not_set'; `relation` is the
    record's relation to the certified default ('overrides' / 'restates' /
    'states') and `detail` carries the offending rationale for 'placeholder'.
    Both lookups normalize through vd.base_name, so an indexed key
    (`slc_field1`) classifies exactly as its base record does in both gates."""
    out = []
    rationales = rationales or {}
    if case_shaped:
        for k in named_internal:
            r = rationales.get(k)
            rel = _relation(k, values, P)
            if r is None:
                out.append(('missing', k, rel, None))
            elif not isinstance(r, str) or r.strip().lower() in PLACEHOLDER_RATIONALE:
                out.append(('placeholder', k, rel, r))
    named = set(named_internal)
    for k in sorted(rationales):
        if k in named:
            continue
        if P.get(vd.base_name(k), {}).get('audience') != 'internal':
            out.append(('not_internal', k, _relation(k, values, P), None))
        else:
            out.append(('not_set', k, _relation(k, values, P), None))
    return out


_REL_PHRASE = {'restates': 'restates the certified default',
               'overrides': 'overrides the certified default',
               'states': 'states a certified default explicitly'}


def internal_override_errors(named_internal, rationales, P, case_shaped=True,
                             values=None):
    """The audit above, rendered in the generator's message vocabulary."""
    msg = []
    for kind, k, rel, detail in internal_override_findings(
            named_internal, rationales, P, case_shaped, values):
        if kind == 'missing':
            msg.append("%s is an internal-tier key whose default IS the certified "
                       "value and this case %s: add an `internal_overrides` entry "
                       "saying why" % (k, _REL_PHRASE[rel]))
        elif kind == 'placeholder':
            msg.append("internal_overrides['%s'] is empty or a placeholder (%r): "
                       "state the reason this case %s" % (k, detail, _REL_PHRASE[rel]))
        elif kind == 'not_internal':
            msg.append("internal_overrides names '%s', which is not an "
                       "internal-tier key -- remove the entry" % k)
        else:
            msg.append("internal_overrides names '%s', which this spec does not "
                       "set -- remove the stale entry" % k)
    return msg


def required_set(spec):
    """The required_now set for these spec flag values (unconditional +
    promotions), reusing the validator's condition logic so the two cannot drift."""
    rl = schema_io.get_required_logic()
    eff = vd.effective({k: vd._safe_num(v, [], 's', 0) for k, v in spec.items()})
    req = set(rl['unconditional_required'])
    for pr in rl['promote']:
        holds, ok = vd.eval_when(pr['when'], eff, spec)
        if ok and holds:
            req |= set(pr['labels'])
    return req


def _group_elicit(spec, P):
    """Elicit prompts for unsatisfied group rules whose members are high-impact."""
    rl = schema_io.get_required_logic()
    eff = vd.effective({k: vd._safe_num(v, [], 's', 0) for k, v in spec.items()})
    out = []

    def high_impact(group):
        return any(P.get(g, {}).get('impact_class') == 'physical_high_impact' for g in group)

    for g in rl.get('at_least_one_of', []):
        if 'when' in g:                              # conditional group (e.g. GW IC); absent => always
            holds, ok = vd._eval_expr(vd.strip_note(g['when']), eff)
            if not (ok and holds):
                continue
        if high_impact(g['group']) and not any(x in spec for x in g['group']):
            out.append("(at least one of) %s" % " | ".join(g['group']))
    for g in rl.get('exactly_one_of', []):
        holds, ok = vd._eval_expr(vd.strip_note(g['when']), eff)
        if ok and holds and high_impact(g['group']):
            n = sum(1 for x in g['group'] if x in spec)
            if n < 1:
                out.append("(exactly one of) %s" % " | ".join(g['group']))
    return out


def _ts_elicit(spec):
    """Time-series probes the user requested (pos_ts<n> set) require i_dir_ts<n> and
    the direction-dependent begin/end pairs -- elicit any that are missing."""
    active = sorted({int(re.match(r'pos_ts(\d+)', k).group(1))
                     for k in spec if re.match(r'pos_ts\d+$', k)})
    out = []
    for n in active:
        if 'i_dir_ts%d' % n not in spec:
            out.append('i_dir_ts%d (time-series probe %d)' % (n, n))
        try:
            di = int(spec.get('i_dir_ts%d' % n))
        except (TypeError, ValueError):
            di = 0
        axes = {1: ('j', 'k'), 2: ('i', 'k'), 3: ('i', 'j')}.get(di, ('i', 'j', 'k'))
        for axis in axes:
            for be in ('beg', 'end'):
                nm = '%s_%s_ts%d' % (axis, be, n)
                if nm not in spec:
                    out.append('%s (time-series probe %d)' % (nm, n))
    return out


def fmt(v):
    """Render a value as a clean deck token (ints stay int; floats keep their form)."""
    if isinstance(v, bool):
        return str(int(v))
    if isinstance(v, float) and v == int(v) and abs(v) < 1e15:
        # keep an integer-valued float readable but unambiguous
        return repr(v)
    if isinstance(v, float) and 'e' in repr(v):
        # 1e-06 -> 1.0e-6: the form the manuals and the shipped decks write
        mant, ex = repr(v).split('e')
        if '.' not in mant:
            mant += '.0'
        return '%se%d' % (mant, int(ex))
    return str(v)


def _ival(v):
    """v as an int (via float) or None."""
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def _nstr(v):
    """Compact numeric string for the header (200000.0 -> '200000', 9.6e4 -> '96000')."""
    try:
        return '%g' % float(v)
    except (TypeError, ValueError):
        return str(v)


MAX_HEADER_CHARS = 96          # readability budget for column-1 '#' lines


def _wrap_header(line):
    """Wrap an over-long column-1 '#' comment onto continuation '#' lines,
    hanging-indented under its 'Label :' prefix. Readability only -- a column-1
    comment line is exempt from the record buffers (param_reader.f split_line()) --
    but it keeps a generated deck's header block legible at any terminal width.
    A '# ---' functional-family banner is never split."""
    if line.startswith('# ---'):
        return [line]
    m = re.match(r'^#(\s*)(\S[^:]*:)?\s*(.*)$', line)
    if not m or len(line) <= MAX_HEADER_CHARS:
        return [line]
    lead, label, body = m.group(1), m.group(2) or '', m.group(3)
    prefix = '#' + lead + label + (' ' if label else '')
    cont = '#' + ' ' * (len(prefix) - 1)
    out, cur = [], prefix
    for w in body.split():
        if len(cur) + len(w) + 1 > MAX_HEADER_CHARS and \
                cur.strip() not in ('#', prefix.strip()):
            out.append(cur.rstrip())
            cur = cont
        cur += w + ' '
    out.append(cur.rstrip())
    return out


def _case_header(spec, meta):
    """A short, human-readable case-description block (all '#' comments) for the deck
    top: purpose, case type, domain, forcing, terrain, assimilation, key assumptions.
    Everything is derived from the spec/meta already in hand -- nothing invented."""
    meta = meta or {}
    bar = '# ' + '=' * 74
    L = [bar, '# warmx.inp  --  generated by gen_deck.py from a confirmed case-spec.']
    tgt = meta.get('target')
    if tgt:
        L.append('#   Purpose : %s' % str(tgt).strip().replace('\n', ' '))
    exc, bg = meta.get('excitation'), meta.get('background')
    bgp = bg.get('primary') if isinstance(bg, dict) else bg
    if exc or bgp:
        et = '+'.join(exc) if isinstance(exc, list) else (exc or '?')
        L.append('#   Case    : %s x %s  (excitation x background)' % (et, bgp or '?'))
    nx, ny, nz = spec.get('Nx'), spec.get('Ny'), spec.get('Nz')
    if nx is not None and nz is not None:
        ext = []
        for kk in ('xL', 'yL'):
            if spec.get(kk) is not None:
                ext.append('%s=%s' % (kk, _nstr(spec[kk])))
        if spec.get('z0') is not None and spec.get('z1') is not None:
            ext.append('z=%s..%s' % (_nstr(spec['z0']), _nstr(spec['z1'])))
        topo = {1: 'Cartesian', 2: 'terrain'}.get(_ival(spec.get('i_grid')), '?')
        L.append('#   Domain  : %sx%sx%s cells, %s [%s]' % (nx, ny, nz, ', '.join(ext), topo))
    if _ival(spec.get('i_damp_wind')) == 1:
        tf = spec.get('t_force')
        L.append('#   Forcing : wind ramp (i_damp_wind=1%s, tanh over 4*t_force)'
                 % ('' if tf is None else ', t_force=%s' % _nstr(tf)))
    else:
        L.append('#   Forcing : none (initial-condition driven)')
    if _ival(spec.get('i_grid')) == 2:
        L.append('#   Terrain : terrain-following lower boundary (built with grid_generation)')
    else:
        L.append('#   Terrain : none (Cartesian box)')
    # the background is read from background.neutral, whose line 1 states its
    # form; the case's background axis names the form the spec confirmed
    form = {'column': 'column form (text, the ladder engine: T, u, v over '
                      'height, static or in #records)',
            'lattice': 'lattice form (binary, the array engine: the '
                       'full-background class)'}.get(bgp)
    L.append('#   Backgr. : background.neutral, %s' % (
        form or 'its form read from line 1 of the staged file'))
    asm = ['the temperature, winds, composition and gravity law of '
           'background.neutral' + (', %s form' % bgp if form else '')]
    amp = spec.get('amplitude')
    if amp is not None:
        try:
            small = abs(float(amp)) <= 0.2
            asm.append('%s-amplitude IC (%s)' % ('small' if small else 'finite',
                                                 'linear' if small else 'nonlinear'))
        except (TypeError, ValueError):
            pass
    asm = [a for a in asm if a]
    if asm:
        L.append('#   Assumes : %s' % '; '.join(asm))
    L += ['# ' + '-' * 74,
          '# keyword in column 1, value in column 2; "#" comment at column 1 only;',
          '# NO blank lines (a blank line ends the deck). Parameters grouped by function.',
          '# Inside each family the case records come first, then the records under',
          '#   "# expert controls:" (numerical, solver and stability controls with a',
          '#   defensible default), then those under "# internal controls (override',
          '#   only):" (implementation choices, calibrated coefficients, instruments).',
          '# "[REQ]" marks a record this deck\'s own flag values make required.',
          bar]
    return L


# Spec keys that are legitimately NOT warmx.inp labels -> dropped silently,
# in two groups so each key's consumer is on the page:
#   MESH_ONLY   the grid stage's grid.inp keys
#               (deck_check.MESH_ONLY compares them against that deck)
#   LAUNCH_ONLY a launch property, not a deck field at all: `ranks` is the
#               mpirun -np count, judged by spec_check through the run
#               stage's launch_check.py (the decomposition rule) and
#               declared NO_DECK by deck_check, so it reaches no artifact
#               the run itself reads
MESH_ONLY = {'xL', 'yL', 'z1', 'zL', 'x0', 'x1', 'y0', 'y1'}
LAUNCH_ONLY = {'ranks'}


def unknown_spec_keys(flat):
    """The keys of a flat spec that name no solver label and are neither
    MESH_ONLY nor LAUNCH_ONLY: the generator refuses them, and spec_check.py
    reports them through this one rule."""
    return [k for k in flat if not schema_io.is_known_label(k)
            and k not in MESH_ONLY and k not in LAUNCH_ONLY]


def generate(spec, meta=None, rationales=None, case_notes=None):
    """Return (lines, elicit). elicit = high-impact params that must be supplied.
    `meta` (optional) carries target/excitation/background for the case-header block.
    `rationales` (optional) is the spec's internal_overrides map {label: reason};
    an internal-tier record named there carries the reason as its inline comment
    instead of the schema's generic purpose statement, so the DECK itself says
    why a certified default was overridden.
    `case_notes` (optional) is the spec's {family title: note or [notes]} map;
    each note is written as a '#   case note:' line under that family's banner.
    It is the generated path's expression of the case-specific banner text a
    hand-authored deck carries -- without it a case that states, say, which of
    the admitted AMR/IMEX pairings it runs could record that only outside the
    deck, and moving such a deck onto a case spec would silently drop it."""
    P = schema_io.get_parameters()
    unknown = unknown_spec_keys(spec)
    if unknown:
        raise SystemExit("ERROR: spec contains unknown keyword(s): %s" % ", ".join(unknown))

    req = required_set(spec)
    emit, elicit = {}, []
    # required fields: from spec, else safe default, else ELICIT
    for name in req:
        if name in spec:
            emit[name] = spec[name]
        else:
            rec = P.get(name, {})
            if rec.get('impact_class') == 'safe_to_default' and rec.get('default') not in (None, 'NONE'):
                # prefer a SAFE authoring default when the source default is unsafe to
                # emit (e.g. i_iono_floor_lock: source 0 refused at i_ionosphere=2;
                # author_default 1).
                emit[name] = rec.get('author_default', rec['default'])
            else:
                elicit.append(name)
    # plus every param the user explicitly set (warmx.inp labels only)
    for name, v in spec.items():
        bn = vd.base_name(name)
        if bn in P and name not in emit:
            emit[name] = v
    # NOTE: slice output (slc_xy_z / slc_xz_y / slc_yz_x) is coordinate-only and single-zone
    # in v1, so there is no zoned-index auto-set to emit here. Zone-aware slice output
    # arrives with a later stage.
    # every emitted value must be a single scalar token (no list/dict/null/whitespace)
    bad = []
    for k, v in emit.items():
        if isinstance(v, (list, dict)) or v is None:
            bad.append('%s=%r' % (k, v))
        elif isinstance(v, str) and (re.search(r'\s', v) or '<' in v):
            bad.append('%s=%r' % (k, v))
    if bad:
        raise SystemExit("ERROR: spec values must be single scalar tokens; bad: " + ", ".join(bad))
    # group rules (at-least-one-of, exactly-N-of) + time-series probes: elicit when
    # an unsatisfied requirement's members are high-impact / user-requested. These
    # are never silently defaulted.
    elicit += _group_elicit(spec, P)
    elicit += _ts_elicit(spec)
    if elicit:
        return None, sorted(set(elicit))

    # Layout: the ONE deck anatomy every WARM-X deck carries (the annotated
    # template's, and deck_annotate.py's).  Records are grouped by FUNCTIONAL
    # FAMILY (GRID, TIME STEPPING, BACKGROUND, IC, BCs, SPONGES, ...) under a
    # '# --- TITLE ---' banner, and inside a family by AUDIENCE TIER through
    # gen_template.by_tier: the case records first, then '# expert controls:',
    # then '# internal controls (override only):'.  The family's own order is
    # preserved inside each tier, and array elements (e.g. w_spongex1) follow
    # their base by element index.  There is no 'uncategorized' group: family
    # completeness is asserted in main() (the same condition gen_template and
    # gen_catalog enforce), so every emitted label is placed -- the count check
    # below states that as a post-condition rather than trusting it.
    def elem_index(k):
        bn = vd.base_name(k)
        return (int(re.match(r'.*?(\d+)$', k).group(1))
                if (bn != k and re.search(r'\d+$', k)) else 0)

    by_base = {}
    for k in emit:
        by_base.setdefault(vd.base_name(k), []).append(k)

    # The required tag is computed from the EMITTED set, not from the spec: a
    # deck is a concrete instance, so a key a defaulted flag promotes here IS
    # required here, and the reader must see that on the page.
    req_now = required_set(emit)

    notes = _case_notes(case_notes)
    # A note for a family THIS deck emits no record of would go nowhere: the
    # loop below skips such a family outright, so the note would be dropped
    # silently and the case record would claim a line the deck does not carry.
    # _case_notes cannot see this -- the emitted set is known only here -- so
    # the second half of its refusal lives at this point.
    emitted_titles = set(title for title, names in FAMILIES
                         if any(n in by_base for n in names))
    silent = sorted(set(notes) - emitted_titles)
    if silent:
        raise SystemExit(
            'ERROR: case_notes names the family %s, of which this deck emits '
            'no record, so the note(s) would be dropped: remove the note, or '
            'state a parameter of that family in the case record'
            % ', '.join(repr(s) for s in silent))
    lines = []
    for h in _case_header(spec, meta):
        lines.extend(_wrap_header(h))
    placed = 0
    for title, names in FAMILIES:
        here = [n for n in names if n in by_base]
        if not here:
            continue
        lines.append('# --- %s ---' % title)
        for txt in notes.get(title, []):
            lines.append(CASE_NOTE + txt)
        for _tier, head, group in by_tier(P, here):
            if head:
                lines.append(head)
            for bn in group:
                rec = P.get(bn, {})
                tag = '[REQ]' if bn in req_now else ''
                for k in sorted(by_base[bn], key=elem_index):
                    # The inline comment is a SHORT purpose statement trimmed
                    # to the reader's record buffers (issue #212).  SCHEMA prose
                    # is not continued: the untrimmed description lives in the
                    # parameter catalog, the lookup surface by design, so the
                    # remainder is discarded.  An internal-tier record the case
                    # record explains carries THAT reason instead: the generic
                    # purpose is already in the catalog, while why this deck
                    # states a certified default exists nowhere else -- so an
                    # over-budget rationale IS continued, below.  Both go
                    # through the same clamp-safe emitter, so the record-buffer
                    # budget still holds.
                    note = (rationales or {}).get(bn) or (rationales or {}).get(k)
                    line, rest = deck_record(k, fmt(emit[k]),
                                             note or rec.get('description', ''),
                                             None if note else rec.get('units'),
                                             tag=('[REQ]' if k in req_now else tag))
                    lines.append(line)
                    # A rationale is AUTHOR text: when it does not fit the
                    # record buffers, the remainder goes on the following
                    # column-1 '#' line -- which the reader consumes without
                    # storing -- so no word the author wrote is lost.  This is
                    # deck_annotate's rule for author text, applied on the
                    # generated path too; schema prose stays uncontinued (the
                    # untrimmed description is in the parameter catalog).
                    if note and rest:
                        lines.append(CONT_MARK + rest)
                    placed += 1
    if placed != len(emit):
        raise SystemExit('ERROR: %d emitted label(s) belong to no family in '
                         'FAMILIES: %s' % (len(emit) - placed, ', '.join(
                             sorted(k for k in emit
                                    if not any(vd.base_name(k) in names
                                               for _t, names in FAMILIES)))))
    return lines, []


def _case_notes(case_notes):
    """{family title: [note, ...]} from the spec's `case_notes` block.

    A title that is not a FAMILIES title would put the note nowhere -- and a
    note nobody sees is worse than no note, because the case record claims to
    carry it -- so it is refused here rather than dropped, and a single string
    is accepted as a one-element list so the common case does not need
    brackets.

    The SECOND way a note goes nowhere -- a legitimate family title of which
    THIS deck emits no record -- cannot be seen from here, because the emitted
    key set is not an argument of this function.  generate() refuses that one,
    naming the family, once the set is known; the split is by what each half
    can see, not by importance.  Before it, the emission loop dropped such a
    note in silence: it skips a family with no records BEFORE it reaches the
    notes."""
    if not case_notes:
        return {}
    if not isinstance(case_notes, dict):
        raise SystemExit('ERROR: case_notes must be an object '
                         '{family title: note or [notes]}')
    titles = set(t for t, _n in FAMILIES)
    out = {}
    for title, val in case_notes.items():
        if title not in titles:
            raise SystemExit(
                "ERROR: case_notes names '%s', which is not a deck family "
                'title; the titles are: %s'
                % (title, ', '.join(sorted(titles))))
        val = [val] if isinstance(val, str) else list(val or [])
        bad = [v for v in val if not isinstance(v, str) or not v.strip()]
        if bad:
            raise SystemExit("ERROR: case_notes['%s'] must be non-empty "
                             'string(s)' % title)
        out[title] = [v.rstrip() for v in val]
    return out


def _sibling_mesh(out_path):
    """The grid.inp a generated deck is validated against.

    One rule, shared with the validator (vd._mesh_deck, over
    vd._mesh_probe_dirs), so the deck a gen_deck self-check reads and the deck
    a later `validate_deck.py <deck>` reads cannot drift apart: the deck's own
    directory first, then ancestors -- up to four of them INSIDE the example
    library, where a multi-case group nests its cases arbitrarily deep below
    the one mesh deck it shares (examples/NZ2D/W3_1536/<variant>/<direction>,
    examples/NZ2D/<window>/<direction>/<posture>), and exactly one anywhere
    else.  The bound is what keeps a deck in an arbitrary directory from
    adopting -- and being georeferenced against -- a stranger's mesh from far
    up the filesystem; it is not a guarantee that the mesh found belongs to
    this deck, only that it was staged beside it or by its own group."""
    return vd._mesh_deck(out_path)


def _selfcheck(text, out_path, mesh='sibling'):
    """Write `text` to a temp file beside `out_path` and validate it. Returns
    (tmp_path, fail, warn); the caller moves the file into place or removes it.
    An exception inside the validation removes the temp file before it
    propagates.
    Both output paths run this -- an invalid deck is neither written nor
    printed (issue #212).

    `mesh` is the mesh deck the mesh-dependent checks run against: the default
    'sibling' resolves it from `out_path` with _sibling_mesh, and None runs no
    mesh-dependent check. The stdout path passes None EXPLICITLY -- its
    out_path is a throwaway mkdtemp directory, whose parent is the system temp
    root, so a sibling probe there would adopt any /tmp/grid.inp left by
    another user as this deck's mesh."""
    tmp = out_path + '.tmp'
    with open(tmp, 'w') as f:
        f.write(text)
    try:
        fail, warn = vd.validate(tmp, _sibling_mesh(out_path)
                                 if mesh == 'sibling' else mesh)
    except BaseException:
        os.remove(tmp)
        raise
    return tmp, fail, warn


def _report_selfcheck_failure(fail, what):
    sys.stderr.write("ERROR: generated deck failed self-validation (%s):\n" % what)
    for f in fail:
        sys.stderr.write("  [FAIL] %s\n" % f)


def main():
    out, args, argv = None, [], sys.argv[1:]
    i = 0
    while i < len(argv):
        if argv[i] in ('-o', '--out'):
            out = argv[i + 1] if i + 1 < len(argv) else None
            i += 2
            continue
        args.append(argv[i])
        i += 1
    if len(args) != 1:
        sys.stderr.write(__doc__)
        return 2
    # Family completeness is a BUILD CONDITION for every generator that groups by
    # family, this one included -- and this is the generator that authors decks.
    # A label with a valid audience but no FAMILIES entry would otherwise reach a
    # production deck under an unread catch-all header, so refuse here with the
    # message gen_template and gen_catalog give (ONE assertion governs all three).
    orphans = uncategorized(schema_io.get_parameters())
    if orphans:
        sys.stderr.write('ERROR: %d schema parameter(s) belong to no family in '
                         'FAMILIES: %s\n' % (len(orphans), ', '.join(orphans)))
        sys.stderr.write('       Add each to its functional family in gen_template.py.\n')
        return 1
    try:
        flat, model = load_spec(args[0])
    except (OSError, ValueError) as e:
        sys.stderr.write("gen_deck: cannot read spec %s: %s\n" % (args[0], e))
        return 2
    # The keys the CASE SPEC itself names, snapshotted BEFORE the model overlay
    # merges in: the internal-tier note below attributes an override to the case
    # record, so it must not count a key the case MODEL supplied.
    spec_named = set(flat)
    flat, warnings, model_errors, overlay_src = apply_model(flat, model)
    for w in warnings:
        sys.stderr.write("NOTE: %s\n" % w)
    if model_errors:
        sys.stderr.write("STOP: the case model rejected this selection:\n")
        for e in model_errors:
            sys.stderr.write("  - %s\n" % e)
        return 3
    spec = flat
    Pa = schema_io.get_parameters()
    rationales = model.get('internal_overrides') or {}
    named_internal = sorted(set(
        n for n in spec_named if Pa.get(vd.base_name(n), {}).get('audience') == 'internal'))
    ov_errs = internal_override_errors(named_internal, rationales, Pa,
                                       model.get('case_shaped'), spec)
    if named_internal and not model.get('case_shaped'):
        # Direction (a) is exempt on a flat parameter dict (there is no case
        # record to carry a reason), so say so: an exemption nobody is told
        # about is indistinguishable from a check that ran and passed.
        sys.stderr.write(
            "NOTE: this spec is a flat parameter dict, so the internal-tier "
            "rationale requirement does not apply to the %d internal key(s) it "
            "names (%s); write it as a case record (physical_decisions / "
            "mechanical_params) to have them explained\n"
            % (len(named_internal), ', '.join(named_internal)))
    if ov_errs:
        sys.stderr.write("STOP: the case record does not explain its internal-tier "
                         "override(s):\n")
        for e in ov_errs:
            sys.stderr.write("  - %s\n" % e)
        return 3
    meta = {'target': model.get('target'), 'excitation': model.get('excitation'),
            'background': model.get('background')}
    lines, elicit = generate(spec, meta, rationales, model.get('case_notes'))
    # Emission policy is unchanged: the generator writes the required set plus
    # every label the spec names, and nothing else.  An internal-tier record in
    # the output is therefore one the case spec asked for -- name those, so an
    # implementation override is a deliberate line in the case record rather
    # than an unnoticed one.
    if named_internal:
        # An internal-tier record either DEPARTS from the certified default or
        # PINS it; the note says which, so a restated default is not reported as
        # an override that does not exist.
        over = [n for n in named_internal
                if restates_default(n, spec.get(n), Pa) is not True]
        same = [n for n in named_internal if n not in over]
        parts = []
        if over:
            parts.append("%d override the certified default (%s)"
                         % (len(over), ', '.join(over)))
        if same:
            parts.append("%d restate the certified default explicitly (%s)"
                         % (len(same), ', '.join(same)))
        sys.stderr.write("NOTE: the case spec names %d internal-tier key(s): %s\n"
                         % (len(named_internal), '; '.join(parts)))
    # The other half of the same accounting: an internal-tier record the CASE
    # MODEL supplied.  Its provenance is the posture name, not the case record,
    # and a reader of the note must be able to tell the two apart -- otherwise a
    # migration that moves a key from the spec into a posture would look like the
    # key disappearing from the record.
    model_internal = {}
    for f, srcname in sorted(overlay_src.items()):
        if f in spec_named:
            continue                       # already reported on the spec line
        if Pa.get(vd.base_name(f), {}).get('audience') == 'internal':
            model_internal.setdefault(srcname, []).append(f)
    for srcname in sorted(model_internal):
        keys = sorted(model_internal[srcname])
        sys.stderr.write(
            "NOTE: the case model supplies %d internal-tier key(s) from posture "
            "'%s': %s\n" % (len(keys), srcname, ', '.join(keys)))
    if elicit:
        P = schema_io.get_parameters()
        sys.stderr.write("STOP: %d high-impact requirement(s) must be supplied (never defaulted):\n" % len(elicit))
        for n in elicit:
            if n.startswith('('):                       # a group requirement
                sys.stderr.write("  - %s\n" % n)
            else:
                rec = P.get(n, {})
                sys.stderr.write("  - %-14s [%s] %s\n" % (n, rec.get('tier', '?'), rec.get('description', '')))
        sys.stderr.write("Provide these in the spec, then re-run.\n")
        return 3

    text = '\n'.join(lines) + '\n'
    if not out:
        # the stdout path self-validates too (issue #212): an invalid deck is
        # never printed, so a redirect cannot capture one. The deck has no
        # directory of its own yet, so NO mesh deck is resolved (mesh=None) and
        # the mesh-dependent slice-bound checks do not run -- pass -o (or
        # re-run validate_deck.py with the mesh) for the complete verdict.
        # mesh=None is passed explicitly because the validation directory is a
        # throwaway mkdtemp whose parent is the system temp root: a sibling
        # probe would resolve a stray /tmp/grid.inp there.
        d = tempfile.mkdtemp(prefix='gen_deck.')
        try:
            _, fail, warn = _selfcheck(text, os.path.join(d, 'warmx.inp'),
                                       mesh=None)
        finally:
            shutil.rmtree(d, ignore_errors=True)
        if fail:
            _report_selfcheck_failure(fail, 'not printed')
            return 1
        for w in warn:
            sys.stderr.write("  [warn] %s\n" % w)
        sys.stdout.write(text)
        return 0
    # write to a temp file, validate, and only move into place if valid.
    tmp, fail, warn = _selfcheck(text, out)
    if fail:
        os.remove(tmp)
        _report_selfcheck_failure(fail, 'not written')
        return 1
    os.replace(tmp, out)
    sys.stderr.write("wrote %s (validated: %d warning(s))\n" % (out, len(warn)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
