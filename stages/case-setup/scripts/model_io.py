#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
model_io.py  --  the case model: two axes (excitation x background) plus the
orthogonal physics-package overlay axis (packages).

Loads case_model.yaml and resolves an intake selection
    {excitation: [...], background: <str|dict>, packages: [...]}
into a warmx.inp FLAG OVERLAY, enforcing the intra-axis exclusions, the one
illegal (excitation x background) cell, and the ROUTING-LEVEL package combos
(packages_excludes -- each a mirror of a schema cross_field rule; deck legality
itself stays in the schema / validate_deck).

An option OR a sub-option may carry `fixes` (one shared code path): an entry
with a selector contributes the user's selector value, one carrying only `fixes`
is a POSTURE -- a static bundle of controls that follows from an intent, kept
here (rule R2) so the generated deck stays an explicit, self-contained record.
The classification is SEMANTIC, not positional: posture_candidates() collects
every fixes-only, selector-less entry of the packages axis, options and
sub-options alike, and an entry whose fixed flags are definitional of its own
name (imex_krylov IS i_dycore 1) is exempted by declaring
`kind: structural`.  Every other candidate carries calibrated magnitudes and
must name a certifying record.  When a posture assigns a flag that another
package also assigns, it declares that package's `exclusion_group`, so the two
cannot be named together; validate_model() refuses a pair that CAN be named
together and fixes one flag to two different values.

A posture may also carry `fixes_when`: a list of {when, fixes} groups applied
only when the `when` clause holds for the RESOLVED selection. It exists for a
key whose legality depends on another package's choice -- i_imp_det_sum is
refused outside the IMEX Krylov core, so `layout_invariant` supplies it under a
guard instead of authoring an illegal deck on an explicit-core case.
Guarded groups are evaluated in a SECOND pass, after every package has
contributed, so the guard sees the whole selection rather than the prefix of the
`packages` list that happens to precede the posture.  PRECEDENCE follows from
that pass structure and is part of the contract: plain `fixes` resolve in
`packages` list order (later names win), and every guarded group resolves after
all of them, so a guarded fix wins over a plain fix regardless of list order.
A pair that would exercise the difference cannot ship -- the shared-flag check
in validate_model() refuses it.

Every posture declares `certifying_record: {file, section}` -- the measurement
record its values come from -- and validate_model() refuses one that does not
(issue #310); tests/test_posture_registry.py reads that record and compares the
values it states to the registry.

The schema (warmx_inp_schema.yaml) stays the single source of truth:
validate_model() checks that every flag the model names -- in an option's or a
sub-option's fixes, or in a selector -- is a real schema label and that every
value the model assigns passes the schema's value_checks; the model never
re-declares parameter structure.

Public API:
    load_model(path=None)                 -> dict
    posture_candidates(path=None)         -> {name: record}  (fixes-only entries)
    postures(path=None)                   -> {name: record}  (the posture registry)
    validate_model(path=None)             -> [errors]   (model-vs-schema consistency)
    resolve(excitation, background, user_flags, packages) -> (overlay:dict, errors:[str])
    missing_selectors(excitation, user_flags, packages, overlay) -> [messages]
"""
import os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
CASE_DIR = os.path.dirname(HERE)
# repo root: <root>/skill/stages/case-setup/scripts -> up three from CASE_DIR
REPO_ROOT = os.path.normpath(os.path.join(CASE_DIR, '..', '..', '..'))
DEFAULT_MODEL = os.path.join(CASE_DIR, 'case_model.yaml')
DEFAULT_MODEL_JSON = os.path.join(CASE_DIR, 'case_model.json')
sys.path.insert(0, HERE)
import schema_io

_MODEL = {}


def load_model(path=None):
    key = path or DEFAULT_MODEL
    if key in _MODEL:
        return _MODEL[key]
    data = None
    try:
        import yaml
        if os.path.exists(key):
            data = yaml.safe_load(open(key))
    except ImportError:
        data = None
    if data is None:
        jp = DEFAULT_MODEL_JSON if (path is None or path.endswith('.yaml')) else path
        if os.path.exists(jp):
            import json
            data = json.load(open(jp))
        else:
            raise RuntimeError('case model not found (install PyYAML to read %s)' % key)
    _MODEL[key] = data
    return data


def posture_candidates(path=None):
    """{name: record} for every packages entry that is a FIXES-ONLY BUNDLE with
    no selector -- options and sub-options alike.

    The classification is semantic, not positional: what an entry does decides
    whether it is a posture, never where in the YAML it is written. An entry
    whose fixed flags are DEFINITIONAL of its own name (imex_krylov IS
    i_dycore 1; amr_static_band IS the static regrid mode) carries
    `kind: structural` and is not a posture; every other candidate carries
    calibrated magnitudes and must name its certifying record."""
    m = load_model(path)
    pk = m['axes'].get('packages', {})
    out = {}
    for recs in (pk.get('options') or {}, pk.get('sub_options') or {}):
        for n, r in recs.items():
            if (r.get('fixes') or r.get('fixes_when')) and not r.get('selector'):
                out[n] = r
    return out


def postures(path=None):
    """The POSTURE REGISTRY: {name: record} for every packages entry that
    carries `fixes` (or a guarded `fixes_when`), NO selector and is not
    classified `kind: structural`.

    That is the definition of a posture -- a static bundle of controls a case
    class implies, whose values come from a measurement record rather than from
    the author. Read the registry through this accessor rather than indexing the
    axes dict, so a consumer cannot miss a new posture."""
    return dict((n, r) for n, r in posture_candidates(path).items()
                if r.get('kind') != 'structural')


def posture_fix_set(name, path=None):
    """{flag: value} a posture fixes, unconditional fixes AND every guarded
    group's fixes -- the full key set the posture is responsible for. A guarded
    key repeated in two groups keeps the last one, which is what resolve() would
    apply."""
    rec = postures(path).get(name) or {}
    out = dict(rec.get('fixes') or {})
    for grp in (rec.get('fixes_when') or []):
        out.update(grp.get('fixes') or {})
    return out


# --- iterate every (flag, value) the model fixes or allows -------------------
def _flag_values(path=None):
    m = load_model(path)
    out = []  # (flag, value, where)
    for axis, ax in m['axes'].items():           # generic: every axis, incl. packages
        for name, opt in ax['options'].items():
            for f, v in (opt.get('fixes') or {}).items():
                out.append((f, v, '%s/%s.fixes' % (axis, name)))
            for i, grp in enumerate(opt.get('fixes_when') or []):
                for f, v in (grp.get('fixes') or {}).items():
                    out.append((f, v, '%s/%s.fixes_when[%d]' % (axis, name, i)))
            sel = opt.get('selector')
            if sel:
                for v in sel['allowed']:
                    out.append((sel['flag'], v, '%s/%s.selector' % (axis, name)))
        for name, sub in ax.get('sub_options', {}).items():
            # a sub-option may carry `fixes` (a static posture bundle) with or
            # without a selector -- the same code path as an option's fixes
            for f, v in (sub.get('fixes') or {}).items():
                out.append((f, v, '%s/sub/%s.fixes' % (axis, name)))
            # a guarded group's fixes are schema-checked exactly like a plain
            # fix: the guard decides WHEN it applies, never WHETHER it is legal
            for i, grp in enumerate(sub.get('fixes_when') or []):
                for f, v in (grp.get('fixes') or {}).items():
                    out.append((f, v, '%s/sub/%s.fixes_when[%d]' % (axis, name, i)))
            sel = sub.get('selector')
            if sel:
                for v in sel['allowed']:
                    out.append((sel['flag'], v, '%s/sub/%s' % (axis, name)))
    return out


def _checks_for(rec):
    """The machine-checkable value bounds for a schema record: value_checks if
    present, else parsed from enum_or_range (so a flag the schema states only by
    its enum_or_range is still guarded against model drift)."""
    vc = rec.get('value_checks')
    if vc:
        return vc
    s = (rec.get('enum_or_range') or '').strip()
    import re as _re
    if _re.fullmatch(r'-?\d+(?:\|-?\d+)+', s):
        return {'enum': [int(x) for x in s.split('|')]}
    m = _re.fullmatch(r'(-?\d+)\.\.(-?\d+)', s)
    if m:
        return {'min': int(m.group(1)), 'max': int(m.group(2))}
    m = _re.fullmatch(r'>=\s*(-?\d+)', s)
    if m:
        return {'min': int(m.group(1))}
    return {}


def validate_model(path=None):
    """Model-vs-schema consistency: every flag is a real label; every value passes
    the schema's value_checks (or its enum_or_range). Keeps the schema the single
    source of truth -- the model can never drift from it."""
    errors = []
    params = schema_io.get_parameters()
    sys.path.insert(0, HERE)
    import validate_deck as vd
    for flag, val, where in _flag_values(path):
        if not schema_io.is_known_label(flag):
            errors.append('%s: flag %r is not a schema label' % (where, flag))
            continue
        vc = _checks_for(params.get(flag, {}))
        if vc:
            err = vd.check_value(flag, val, vc)
            if err:
                errors.append('%s: %s (violates schema bounds)' % (where, err))
    # packages_excludes rows must reference real package names / schema labels
    m = load_model(path)
    pk = m['axes'].get('packages', {})
    known = set(pk.get('options', {})) | set(pk.get('sub_options', {}))
    for i, row in enumerate(m.get('packages_excludes', [])):
        names = list(row.get('packages_any', []))
        if row.get('package'):
            names.append(row['package'])
        for nm in names:
            if nm not in known:
                errors.append('packages_excludes[%d]: %r is not a packages option' % (i, nm))
        for f in (row.get('when') or {}):
            if not schema_io.is_known_label(f):
                errors.append('packages_excludes[%d].when: flag %r is not a schema label' % (i, f))
                continue
            err = _uncomparable_when_key(f)
            if err:
                errors.append('packages_excludes[%d].when: %s' % (i, err))
    # `fixes_when` guards: the when-keys must be schema labels (an unknown name
    # would make the guard permanently false and silently disable the group),
    # and the construct is resolved on the packages axis ONLY -- a group written
    # anywhere else would never be applied.
    for axis, ax in m['axes'].items():
        for kind, recs in (('option', ax.get('options', {})),
                           ('sub-option', ax.get('sub_options', {}))):
            for name, rec in recs.items():
                groups = rec.get('fixes_when') or []
                if groups and axis != 'packages':
                    errors.append('%s %s %r: fixes_when is resolved on the packages '
                                  'axis only' % (axis, kind, name))
                for i, grp in enumerate(groups):
                    if not (grp.get('when') or {}):
                        errors.append('%s %r fixes_when[%d]: an empty `when` is an '
                                      'unconditional fix -- move it to `fixes`'
                                      % (kind, name, i))
                    if not (grp.get('fixes') or {}):
                        errors.append('%s %r fixes_when[%d]: no `fixes` to apply'
                                      % (kind, name, i))
                    for f in (grp.get('when') or {}):
                        if not schema_io.is_known_label(f):
                            errors.append('%s %r fixes_when[%d].when: flag %r is not a '
                                          'schema label' % (kind, name, i, f))
                            continue
                        err = _uncomparable_when_key(f)
                        if err:
                            errors.append('%s %r fixes_when[%d].when: %s'
                                          % (kind, name, i, err))
    # THE POSTURE REGISTRY CONTRACT (issue #310). A posture -- a packages
    # sub-option with `fixes`/`fixes_when` and no selector -- carries values that
    # came from a measurement record, not from the author, so it must NAME that
    # record in a form a program can follow. Without this the pointer lives only
    # in free-text `desc` and a re-certification that edits the record can leave
    # the registry behind, shipping a superseded value into every generated deck.
    for name, rec in posture_candidates(path).items():
        kind_ = rec.get('kind')
        if kind_ not in (None, 'structural'):
            errors.append("packages entry %r: unknown `kind` %r (the only "
                          "classification is 'structural')" % (name, kind_))
        if kind_ == 'structural':
            # A structural entry's fixes DEFINE its own name, so there is no
            # measurement behind them and no record to point at.
            if rec.get('certifying_record'):
                errors.append("packages entry %r is classified structural but "
                              "declares a certifying_record -- a bundle with a "
                              "measurement record is a posture, drop the `kind`"
                              % name)
            continue
        cr = rec.get('certifying_record')
        if not isinstance(cr, dict):
            errors.append("posture %r: no certifying_record {file, section} -- name "
                          "the measurement record its values come from (or declare "
                          "`kind: structural` if its fixes define the package name)"
                          % name)
            continue
        f, sec = cr.get('file'), (cr.get('section') or '')
        if not f:
            errors.append("posture %r: certifying_record has no `file`" % name)
        elif not os.path.isfile(os.path.join(REPO_ROOT, f)):
            errors.append("posture %r: certifying_record file %r does not exist"
                          % (name, f))
        if not str(sec).strip():
            errors.append("posture %r: certifying_record has no `section`" % name)
        elif f and os.path.isfile(os.path.join(REPO_ROOT, f)):
            # The section is the pointer a RE-CERTIFIER follows, so it has to
            # resolve: a stale one sends the edit to the wrong place, which is
            # the failure the registry exists to close.
            if section_line(f, sec) is None:
                errors.append("posture %r: certifying_record section %r is not a "
                              "heading of %s" % (name, sec, f))
    # REFERENTIAL INTEGRITY. Each of these names another entry of the model, and
    # a typo or a rename silently DISABLES the guard rather than failing: an
    # unresolvable exclusion_group leaves its member alone in a one-member group
    # (the exclusion never fires), and an unresolvable only_with / requires_all
    # target makes its sub-option permanently unselectable. Both are checked
    # here so the model cannot ship with a dangling reference.
    declared_groups = set(x.get('group') for x in m.get('exclusions', []))
    for axis, ax in m['axes'].items():
        # only_with / requires_all name a peer within the SAME axis: a packages
        # sub-option names packages entries, a background sub-option names a
        # background option (its `primary`).
        if axis == 'packages':
            peers = set(ax.get('options', {})) | set(ax.get('sub_options', {}))
        else:
            peers = set(ax.get('options', {}))
        for kind, recs in (('option', ax.get('options', {})),
                           ('sub-option', ax.get('sub_options', {}))):
            for name, rec in recs.items():
                where = '%s %s %r' % (axis, kind, name)
                for word in ('only_with', 'requires_all'):
                    tgt = rec.get(word)
                    tgt = [tgt] if isinstance(tgt, str) else list(tgt or [])
                    for t in tgt:
                        if t not in peers:
                            errors.append('%s: %s target %r is not a %s option'
                                          % (where, word, t, axis))
                g = rec.get('exclusion_group')
                if g and g not in declared_groups:
                    errors.append("%s: exclusion_group %r has no row in `exclusions`"
                                  % (where, g))

    # NO SILENT CONFLICT BETWEEN TWO PACKAGES THAT CAN BE NAMED TOGETHER.
    # resolve() applies plain fixes in list order and guarded groups afterwards,
    # so two entries assigning one flag different values would resolve by a rule
    # (which pass, then which position) rather than by the case author's intent.
    # The model may express a real conflict only through an exclusion -- an
    # `exclusion_group` or a packages_excludes pairing -- so a pair that is
    # nameable together and disagrees on a flag is refused here.
    pk_recs = dict(pk.get('options') or {})
    pk_recs.update(pk.get('sub_options') or {})

    def _pair_excluded(a, b):
        ga = pk_recs[a].get('exclusion_group')
        if ga and ga == pk_recs[b].get('exclusion_group'):
            return True
        for row in m.get('packages_excludes', []):
            tgt, pany = row.get('package'), list(row.get('packages_any') or [])
            if row.get('advise'):
                continue
            if tgt and ((tgt == a and b in pany) or (tgt == b and a in pany)):
                return True
        return False

    def _all_fixes(rec):
        out = dict(rec.get('fixes') or {})
        for grp in (rec.get('fixes_when') or []):
            out.update(grp.get('fixes') or {})
        return out

    pk_names = sorted(pk_recs)
    for i, a in enumerate(pk_names):
        for b in pk_names[i + 1:]:
            if _pair_excluded(a, b):
                continue
            fa, fb = _all_fixes(pk_recs[a]), _all_fixes(pk_recs[b])
            for f in sorted(set(fa) & set(fb)):
                if not _same_value(fa[f], fb[f]):
                    errors.append(
                        "packages %r and %r can be named together and both fix %s "
                        "(%s vs %s) -- agree the value, or separate them with an "
                        "exclusion_group / packages_excludes row"
                        % (a, b, f, fa[f], fb[f]))
    return errors


def missing_selectors(excitation, user_flags, packages=None, overlay=None):
    """Excitation options and package options/sub-options may carry a selector flag
    (i_ionosphere / amr_ind / i_iono_bc_* / i_amr_subcycle) whose
    VALUE the user must supply -- a 'fixes' flag always lands in the overlay, but
    a selector does not. Return one message per selection whose selector flag is
    absent, so the caller elicits it (closes e.g. the
    packages:[ionosphere]-with-no-i_ionosphere no-op -- not promoted-required by
    the schema).

    `overlay` is the image resolve() produced for the SAME selection. A selector
    a posture already fixes is SUPPLIED, not missing: amr_wave_recipe fixes
    amr_ind 3 and is requires_all its selector-carrying partner amr_dynamic, so
    without this the one posture in the registry that fixes a partner's selector
    could not be named without restating the value the posture exists to carry --
    the two-places-one-value shape the posture contract forbids. No posture fixes
    a PHYSICAL selector (i_ionosphere is in no fix set), so no elicitation is
    weakened."""
    m = load_model()
    exc = m['axes']['excitation']['options']
    ov = overlay or {}
    out = []

    def _absent(flag):
        return user_flags.get(flag) is None and ov.get(flag) is None

    for e in (excitation or []):
        sel = exc.get(e, {}).get('selector')
        if sel and _absent(sel['flag']):
            out.append("excitation '%s' requires %s (one of %s)" % (e, sel['flag'], sel['allowed']))
    pk = m['axes'].get('packages', {})
    popt, psub = pk.get('options', {}), pk.get('sub_options', {})
    for p in (packages or []):
        sel = (popt.get(p) or psub.get(p) or {}).get('selector')
        if sel and _absent(sel['flag']):
            out.append("package '%s' requires %s (one of %s)" % (p, sel['flag'], sel['allowed']))
    return out


def _as_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _as_float(v):
    """A spec/model value as a float, through the deck token grammar the rest of
    the stage uses (Fortran d/D exponents, the c/k/m magnitude suffixes), so a
    spec that writes `1.0d-6` compares equal to a model value 1.0e-6."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        import validate_deck as _vd            # HERE is on sys.path (module head)
        return float(_vd._num(v))
    except (TypeError, ValueError, AttributeError):
        return None


def _same_value(a, b):
    """True when a stated value and a model-fixed value are the SAME number.
    Numeric comparison (relative 1e-9) so 1e-06 == 1.0e-6 == '1.0d-6'; falls
    back to a stripped string compare for a non-numeric value."""
    fa, fb = _as_float(a), _as_float(b)
    if fa is not None and fb is not None:
        if fa == fb:
            return True
        scale = max(abs(fa), abs(fb))
        return abs(fa - fb) <= 1e-9 * scale
    return str(a).strip() == str(b).strip()


def _schema_default(flag):
    """The schema default of a flag, as a number where its token parses -- i.e.
    the value a deck that does not state the key actually runs with. An array
    element (k_interface1) resolves through its base record. None when the
    schema records no default (the key must then be stated to be compared)."""
    try:
        import validate_deck as _vd            # HERE is on sys.path (module head)
        rec = schema_io.get_parameters().get(_vd.base_name(flag))
    except (ImportError, AttributeError, KeyError):
        return None
    if not rec:
        return None
    d = rec.get('default')
    if d in (None, 'NONE'):
        return None
    try:
        return _vd._num(d)
    except (ValueError, TypeError):
        return d


def _uncomparable_when_key(flag):
    """A `when` clause compares the RESOLVED selection against a value, and an
    absent flag compares as its SCHEMA DEFAULT (_when_holds). A flag with no
    schema default therefore makes the whole clause fail as soon as the
    selection omits it -- silently disabling the row, which is fail-OPEN for a
    refusal row. Return an error message for such a flag, else ''.

    A flag the schema requires unconditionally is comparable in practice: no
    deck reaches the resolver without it, and gen_deck's required-set check
    stops one that tries."""
    if _schema_default(flag) is not None:
        return ''
    try:
        req = set(schema_io.get_required_logic()['unconditional_required'])
    except Exception:
        req = set()
    if flag in req:
        return ''
    return ("flag %r has no schema default and is not unconditionally required, "
            "so a selection that omits it can never satisfy this clause -- the "
            "row would be silently inert" % flag)


# reStructuredText section underline: a run of one punctuation character
_RST_UNDERLINE = None


def _headings(relpath):
    """[(line_no, level, text)] for the section headings of a Markdown or
    reStructuredText file, line numbers 1-based.

    Markdown levels are the '#' count.  reStructuredText has no fixed
    character-to-level map, so levels follow the order in which the underline
    characters first appear -- the docutils rule.  Used to resolve a posture's
    `certifying_record.section` to a real heading and to bound that section."""
    global _RST_UNDERLINE
    if _RST_UNDERLINE is None:
        import re as _re
        _RST_UNDERLINE = _re.compile(r'^([!-/:-@\[-`{-~])\1+\s*$')
    path = os.path.join(REPO_ROOT, relpath)
    try:
        with open(path, errors='replace') as fh:
            lines = fh.read().split('\n')
    except OSError:
        return []
    out, order = [], []
    if relpath.endswith('.rst'):
        for i, ln in enumerate(lines[:-1]):
            text = ln.rstrip()
            nxt = lines[i + 1].rstrip()
            if not text.strip() or not _RST_UNDERLINE.match(nxt):
                continue
            if len(nxt.strip()) < len(text.strip()):
                continue
            ch = nxt.strip()[0]
            if ch not in order:
                order.append(ch)
            out.append((i + 1, order.index(ch), text.strip()))
    else:
        for i, ln in enumerate(lines):
            st = ln.rstrip()
            if not st.startswith('#'):
                continue
            n = len(st) - len(st.lstrip('#'))
            if 1 <= n <= 6 and st[n:n + 1] in (' ', '\t'):
                out.append((i + 1, n, st[n:].strip()))
    return out


def section_span(relpath, section):
    """(first_line, last_line) of the named section of `relpath`, 1-based and
    inclusive, or None when no heading carries that exact text.

    The section ends at the next heading of the same or a higher level, so a
    consumer can ask whether a claim marker really lies inside the section a
    posture declares."""
    heads = _headings(relpath)
    want = ' '.join(str(section).split())
    for i, (ln, lvl, text) in enumerate(heads):
        if ' '.join(text.split()) != want:
            continue
        end = None
        for ln2, lvl2, _t in heads[i + 1:]:
            if lvl2 <= lvl:
                end = ln2 - 1
                break
        if end is None:
            try:
                with open(os.path.join(REPO_ROOT, relpath), errors='replace') as fh:
                    end = len(fh.read().split('\n'))
            except OSError:
                end = ln
        return (ln, end)
    return None


def section_line(relpath, section):
    """The 1-based line of the named heading, or None when it does not exist."""
    sp = section_span(relpath, section)
    return sp[0] if sp else None


def _when_holds(cond, merged):
    """True when every (flag, value) of a `when` clause matches the RESOLVED
    selection.

    A flag the selection does not state compares as its SCHEMA DEFAULT -- the
    value the run would use -- not as 'absent'. Without that, a row keyed on a
    normally-omitted flag never fires: `when: {Ny: 1, k_interface1: 0}` describes
    the unzoned 2-D class, which is exactly the class whose specs state neither
    key, so an absent-means-no-match comparison would let every deck it is meant
    to catch through. A flag with no schema default cannot be compared and the
    clause does not hold."""
    for f, v in (cond or {}).items():
        actual = merged.get(f)
        if actual is None:
            actual = _schema_default(f)
        if actual is None or not _same_value(actual, v):
            return False
    return True


def _apply_fixes(overlay, rec, source, user_flags, errors):
    """Merge one option's / sub-option's `fixes` into the overlay, refusing any
    fix that CONTRADICTS a value the case spec states.

    A `fixes` bundle is the model's decision for a flag the selection implies.
    When the spec states the same key with the same value the restatement is
    redundant but harmless and passes silently; when it states a DIFFERENT value
    the two records disagree, and silently overwriting it would put a value in
    the deck that the confirmed case record did not choose (the departure would
    resurface only later, as an unattributed deck_check MISMATCH). So the
    disagreement is an error here, naming the source, the key, both values and
    the two ways to resolve it."""
    for f, v in (rec.get('fixes') or {}).items():
        stated = user_flags.get(f)
        if stated is not None and not _same_value(stated, v):
            errors.append("%s fixes %s %s but the case spec states %s -- "
                          "drop the posture or the explicit value"
                          % (source, f, v, stated))
        overlay[f] = v


def resolve(excitation, background, user_flags=None, packages=None, notes=None):
    """Resolve a selection into a flag overlay. user_flags = the flat spec values
    (physical_decisions + mechanical) so excitation/package selector values can be
    range-checked and so a `fixes` bundle that CONTRADICTS a stated value is
    refused (_apply_fixes). packages = the multi-select overlay list (options and
    sub-options of axes.packages by NAME). Returns (overlay, errors). overlay is
    merged by the caller (it carries the fixed flags; the user supplies the
    physical selector values). `notes` is an optional list the caller passes in to
    collect informational messages (not errors), e.g. a duplicated package name."""
    user_flags = user_flags or {}
    if notes is None:
        notes = []
    m = load_model()
    exc = m['axes']['excitation']['options']
    bg = m['axes']['background']['options']
    subs = m['axes']['background'].get('sub_options', {})
    overlay, errors, groups = {}, [], {}

    excitation = list(excitation or [])
    if not excitation:
        errors.append("excitation axis is required (multi-select; use ['none'] for no wave source)")
    for e in excitation:
        opt = exc.get(e)
        if opt is None:
            errors.append("unknown excitation option '%s' (valid: %s)" % (e, ', '.join(exc)))
            continue
        _apply_fixes(overlay, opt, "excitation '%s'" % e, user_flags, errors)
        g = opt.get('exclusion_group')
        if g:
            groups.setdefault(g, []).append('excitation:%s' % e)
        sel = opt.get('selector')
        if sel:
            v = user_flags.get(sel['flag'])
            if v is not None and _as_int(v) not in sel['allowed']:
                errors.append("%s for excitation '%s' must be one of %s (got %s)"
                              % (sel['flag'], e, sel['allowed'], v))

    if isinstance(background, str):
        background = {'primary': background}
    background = dict(background or {})
    primary = background.pop('primary', None)
    if primary is None:
        errors.append("background axis is required (single-select 'primary')")
    elif primary not in bg:
        errors.append("unknown background '%s' (valid: %s)" % (primary, ', '.join(bg)))
    else:
        _apply_fixes(overlay, bg[primary], "background '%s'" % primary, user_flags, errors)
    for sub, val in background.items():
        sopt = subs.get(sub)
        if sopt is None:
            errors.append("unknown background sub-option '%s' (valid: %s)" % (sub, ', '.join(subs)))
            continue
        if sopt.get('only_with') and sopt['only_with'] != primary:
            errors.append("sub-option '%s' is only valid with background '%s'" % (sub, sopt['only_with']))
        _apply_fixes(overlay, sopt, "background sub-option '%s'" % sub, user_flags, errors)
        sel = sopt.get('selector')
        if sel is not None:
            if _as_int(val) not in sel['allowed']:
                errors.append("background sub-option '%s'=%s must be one of %s" % (sub, val, sel['allowed']))
            overlay[sel['flag']] = val
        g = sopt.get('exclusion_group')
        if g:
            groups.setdefault(g, []).append('background:%s' % sub)

    # --- the packages overlay axis (multi-select; options + sub-options by name,
    # a sub-option being either a selector overlay or a fixes-only posture)
    pk = m['axes'].get('packages', {})
    popt, psub = pk.get('options', {}), pk.get('sub_options', {})
    if isinstance(packages, str):
        packages = [packages]
    packages = list(packages or [])
    # De-duplicate while PRESERVING ORDER: a name repeated in the list is the
    # same single selection, so it must not present itself to the exclusion
    # groups as two members (which would report 'pick at most one of [X, X]',
    # an unactionable message). The duplication is still reported, as a note.
    dups = sorted(set(x for i, x in enumerate(packages) if x in packages[:i]))
    if dups:
        packages = list(dict.fromkeys(packages))
        notes.append('package(s) named more than once in `packages`, counted once: %s'
                     % ', '.join(dups))
    for p in packages:
        rec = popt.get(p)
        if rec is None:
            rec = psub.get(p)
            if rec is None:
                errors.append("unknown package '%s' (valid: %s)"
                              % (p, ', '.join(list(popt) + list(psub))))
                continue
            # only_with = OR (any one of the named packages satisfies it);
            # requires_all = AND (every named package must be present). Both are
            # membership conditions on the same `packages` list; the two words
            # exist because a single-element only_with reads like an AND and
            # cannot express 'this needs BOTH the module and its envelope'.
            need = rec.get('only_with')
            need = [need] if isinstance(need, str) else list(need or [])
            if need and not any(x in packages for x in need):
                errors.append("package sub-option '%s' is only valid with %s"
                              % (p, ' or '.join("'%s'" % x for x in need)))
            need_all = rec.get('requires_all')
            need_all = [need_all] if isinstance(need_all, str) else list(need_all or [])
            missing = [x for x in need_all if x not in packages]
            if missing:
                errors.append("package sub-option '%s' requires %s; missing: %s"
                              % (p, ' and '.join("'%s'" % x for x in need_all),
                                 ', '.join("'%s'" % x for x in missing)))
        _apply_fixes(overlay, rec, "package '%s'" % p, user_flags, errors)
        g = rec.get('exclusion_group')
        if g:
            groups.setdefault(g, []).append('packages:%s' % p)
        sel = rec.get('selector')
        if sel:
            v = user_flags.get(sel['flag'])
            if v is not None and _as_int(v) not in sel['allowed']:
                errors.append("%s for package '%s' must be one of %s (got %s)"
                              % (sel['flag'], p, sel['allowed'], v))

    for g, members in groups.items():
        if len(members) > 1:
            reason = next((x['reason'] for x in m['exclusions'] if x['group'] == g), '')
            errors.append("exclusion '%s': pick at most one of %s -- %s" % (g, members, reason))

    for cell in m['illegal_cells']:
        if primary == cell['background'] and any(e in cell['excitation_any'] for e in excitation):
            errors.append("ILLEGAL cell (%s x %s): %s"
                          % ('/'.join(e for e in excitation if e in cell['excitation_any']),
                             primary, cell['reason']))

    # GUARDED FIXES, SECOND PASS. A `fixes_when` group applies only when its
    # `when` clause holds for the RESOLVED selection, so it runs after the whole
    # packages loop: `layout_invariant` named BEFORE `iono_two_way_envelope` in
    # the list would otherwise see no dynamical core and silently withhold the
    # IMEX inner-product key. The contradiction refusal is the same one a plain
    # fix takes -- a guarded fix is still the model's decision for that flag.
    merged = dict(user_flags)
    merged.update(overlay)
    for p in packages:
        rec = popt.get(p) or psub.get(p)
        if rec is None:
            continue
        for grp in (rec.get('fixes_when') or []):
            cond = grp.get('when') or {}
            if not _when_holds(cond, merged):
                continue
            _apply_fixes(overlay, {'fixes': grp.get('fixes') or {}},
                         "package '%s' (when %s)"
                         % (p, ' and '.join('%s %s' % (f, cond[f]) for f in sorted(cond))),
                         user_flags, errors)

    # ROUTING-LEVEL package combos (each row cites the schema cross_field rule
    # that hard-gates it; validate_deck stays the legality gate). Rows with only
    # a `note` are documentation summaries, not resolver rules; a row with
    # `advise: true` mirrors a solver NOTE rather than a refusal, so it adds
    # its reason to `notes` and refuses nothing.
    merged = dict(user_flags)
    merged.update(overlay)
    for row in m.get('packages_excludes', []):
        tgt = row.get('package')
        if not tgt or tgt not in packages:
            continue
        # `packages_any` (the other side of the pairing) is OPTIONAL: a row may
        # instead key on the RESOLVED flag through `when` alone, which covers
        # every package -- named or posture -- that supplies that flag, so a new
        # posture pinning a core cannot slip past the row by not being on a list.
        pany = list(row.get('packages_any', []))
        if pany and not any(p in packages for p in pany):
            continue
        cond = row.get('when') or {}
        if not (pany or cond):
            continue
        if _when_holds(cond, merged):
            lhs = ('/'.join(p for p in packages if p in pany) if pany
                   else ' and '.join('%s=%s' % (f, v) for f, v in sorted(cond.items())))
            if row.get('advise'):
                # an ADVISORY row: the solver admits the deck (a NOTE at
                # run time, no schema rule), so the model states the
                # measurement and the selection stands
                if notes is not None:
                    notes.append("NOTE (%s x %s): %s" % (lhs, tgt, row['reason']))
                continue
            errors.append("ILLEGAL package combo (%s x %s): %s"
                          % (lhs, tgt, row['reason']))
    return overlay, errors


if __name__ == "__main__":
    # The model-vs-schema contract, runnable by hand. The COMPOSITION rules
    # (exclusion groups, only_with / requires_all, the routing rows) and the pins
    # that hold the posture values against their certifying record are pytest
    # cases in tests/test_case_model_postures.py, so they run in the automated
    # gate instead of only when someone types this command.
    errs = validate_model()
    print('model validation vs schema:', 'OK' if not errs else 'FAIL')
    for e in errs:
        print('  -', e)
    print('composition rules and posture-value pins: '
          'tests/test_case_model_postures.py '
          '(run: python3 -m pytest tests/test_case_model_postures.py -q)')
    sys.exit(1 if errs else 0)
