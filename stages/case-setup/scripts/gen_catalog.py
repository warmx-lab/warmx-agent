#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
gen_catalog.py  --  regenerate the two human-readable warmx.inp parameter
catalogs FROM the schema, so the prose can never re-declare (and drift from)
the structure.

Outputs, both carrying the GENERATED sentinel the single-source-of-truth test
keys on -- a generated catalog is allowed to show types/defaults because it is
derived, not a second source:

  warmx/reference/warmx-inp-parameters.md         the reference the staged
      agent tooling under skill/ resolves a parameter against (Markdown, one
      table row per key, plus the parser rules and the internal-control index);

  doc/source/user/parameter_reference.rst         the manual page a person
      reads (RST, one definition-list entry per key under its family and tier,
      plus a generated required-key section and the enum tables, which give
      the meaning of each value of a labelled key).

Run: python3 gen_catalog.py
"""
import os, re, sys, textwrap

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
REPO = os.path.dirname(SKILL)
OUT = os.path.join(SKILL, 'warmx', 'reference', 'warmx-inp-parameters.md')
RST_OUT = os.path.join(REPO, 'doc', 'source', 'user', 'parameter_reference.rst')

# The committed locations, captured before any caller redirects the two above.
_OUT_COMMITTED = os.path.abspath(OUT)
_RST_COMMITTED = os.path.abspath(RST_OUT)
sys.path.insert(0, HERE)
from schema_io import load_schema
from gen_template import FAMILIES, req_marker, by_tier, uncategorized

SENTINEL = 'GENERATED from warmx_inp_schema.yaml'


# The index promises a ONE-LINE purpose, so the cut is a length budget as well
# as a separator: a description written without '. ' or ' -- ' (several use
# ';' or a parenthetical instead) would otherwise render as a paragraph inside
# a table cell, which is exactly what the index exists to avoid.
PURPOSE_BUDGET = 110


def one_line(desc):
    """The first clause of a parameter description, within the budget."""
    text = ' '.join((desc or '').split())
    for sep in ('. ', ' -- ', '; '):
        text = text.split(sep)[0]
    text = text.strip().rstrip('.').rstrip()
    if len(text) <= PURPOSE_BUDGET:
        return text
    cut = text[:PURPOSE_BUDGET].rsplit(' ', 1)[0].rstrip(' ,;:(')
    return cut + ' ...'


# ===========================================================================
# The RST rendering of the same records: doc/source/user/parameter_reference.rst
#
# The Markdown catalog above serves the tooling under skill/; this second
# artifact is the manual page a person reads, generated from the same schema so
# the two can never disagree.  RST is not Markdown: the schema prose is written
# with Markdown code spans and contains characters docutils reads as inline
# markup, so every string that leaves the schema passes through md_to_rst().
# ===========================================================================

RST_SENTINEL = SENTINEL
RST_WIDTH = 78

TIER_TITLE = {'user': 'User',
              'expert': 'Expert controls',
              'internal': 'Internal controls (override only)'}

MARKER_WORD = {'REQ': 'required',
               'req?': 'conditionally required',
               'opt': 'optional'}

_ALNUM = re.compile(r'[A-Za-z0-9]')
_CODE_SPAN = re.compile(r'`([^`]+)`')


def rst_escape(text):
    """Escape the docutils inline-markup characters in generated prose.

    Order matters.  The backslash goes first, so the escapes added afterwards
    are not themselves escaped; then the three markup openers; then an
    underscore, but ONLY where it does not sit between two alphanumerics.
    ``a_b`` is ordinary text and needs no escape, while a trailing underscore
    (including one that now precedes an escaped ``*``) is reference syntax:
    left bare it turns ``i_scale_*`` into an undefined reference and fails the
    documentation build.
    """
    return _escape_chars(' '.join((text or '').split()))


def _escape_chars(text):
    """rst_escape without the whitespace normalisation, so a caller that has
    already normalised the whole string can escape a fragment of it without
    losing the space that separates it from the next fragment."""
    text = text.replace('\\', '\\\\')
    for ch in ('*', '`', '|'):
        text = text.replace(ch, '\\' + ch)
    out = []
    for i, ch in enumerate(text):
        if ch == '_':
            prev = text[i - 1] if i else ''
            nxt = text[i + 1] if i + 1 < len(text) else ''
            if not (_ALNUM.match(prev) and _ALNUM.match(nxt)):
                out.append('\\')
        out.append(ch)
    return ''.join(out)


def md_to_rst(text):
    """Schema prose (authored as Markdown) rendered as RST.

    A single-backtick span is a code span in Markdown but *interpreted text* in
    RST, so it becomes a double-backtick literal; everything outside a span is
    escaped.  Applied to every human-written schema string that reaches the
    page: descriptions, notes, constraints, conditions and family intros.
    """
    out, pos = [], 0
    text = ' '.join((text or '').split())
    for m in _CODE_SPAN.finditer(text):
        if not m.group(1).strip():
            continue           # an empty literal is not valid RST; escape it
        out.append(_escape_chars(text[pos:m.start()]))
        out.append('``%s``' % m.group(1))
        pos = m.end()
    out.append(_escape_chars(text[pos:]))
    return ''.join(out)


def rst_wrap(text, indent='', width=RST_WIDTH):
    """Wrap already-escaped RST prose to the source width.

    Breaking only at existing spaces leaves every inline-markup construct
    intact: an RST paragraph is re-joined at parse time, so a literal that
    spans two source lines still renders as one literal.
    """
    if not text:
        return []
    lines = textwrap.wrap(text, width=width, initial_indent=indent,
                          subsequent_indent=indent, break_long_words=False,
                          break_on_hyphens=False)
    return lines or [indent + text]


def rst_field(name, text, indent='   '):
    """One ``:Name: value`` field-list entry, wrapped with its continuation
    lines indented inside the field body."""
    body = ':%s: %s' % (name, text)
    lines = textwrap.wrap(body, width=RST_WIDTH, initial_indent=indent,
                          subsequent_indent=indent + '   ',
                          break_long_words=False, break_on_hyphens=False)
    return lines or [indent + body]


def rst_bullet(text):
    """One bullet-list item, wrapped with its continuation lines aligned."""
    lines = textwrap.wrap('- ' + text, width=RST_WIDTH, subsequent_indent='  ',
                          break_long_words=False, break_on_hyphens=False)
    return lines or ['- ' + text]


_BOOL_TAIL = ('not', 'and', 'or', '+', '-', '*', '/', '=', '<', '>')
_OPS = ('==', '!=', '>=', '<=', '<', '>')


def _split_condition(text):
    """(expression, trailing gloss) for a schema condition.

    Several conditions append a parenthetical explanation to the expression
    check_inputs.f actually tests.  Rendering the whole string as one literal
    puts prose in a code face, so the gloss is separated -- but only when the
    text before the parenthesis is a complete expression: a condition whose
    parenthesis is part of the expression itself (``... and not (a == b)``)
    ends in a boolean keyword or an operator and is left whole.
    """
    text = ' '.join((text or '').split())
    if not text.endswith(')'):
        return text, ''
    depth = 0
    for i in range(len(text) - 1, -1, -1):
        if text[i] == ')':
            depth += 1
        elif text[i] == '(':
            depth -= 1
            if depth == 0:
                head = text[:i].rstrip()
                if (head and i and text[i - 1] == ' '
                        and head.count('(') == head.count(')')
                        and not head.split()[-1] in _BOOL_TAIL):
                    return head, text[i + 1:-1]
                return text, ''
    return text, ''


def rst_literal(text):
    """A schema condition rendered for the page.

    An expression goes in a literal; a condition written as prose (``i_sponge
    x1-bit set``) carries no comparison operator and stays prose; a trailing
    gloss follows the literal as prose in parentheses.
    """
    head, gloss = _split_condition(text)
    if '`' in head:
        out = md_to_rst(head)
    elif any(op in head for op in _OPS):
        out = '``%s``' % head
    else:
        out = md_to_rst(head)
    if gloss:
        out += ' (%s)' % md_to_rst(gloss)
    return out


def rst_key_list(names, indent='', width=RST_WIDTH):
    """A wrapped comma-separated run of key literals."""
    return rst_wrap(', '.join('``%s``' % n for n in names), indent=indent,
                    width=width)


def range_prose(vc):
    """``value_checks`` as a range phrase; an enum is rendered as a table."""
    bits = []
    for key, op in (('min', '>='), ('min_exclusive', '>'),
                    ('max', '<='), ('max_exclusive', '<')):
        if (vc or {}).get(key) is not None:
            bits.append('``%s %s``' % (op, vc[key]))
    return ', '.join(bits)


def enum_table(rec, indent='   '):
    """The permitted values of an enum key, with the solver default marked
    and, for a key that carries value labels, the meaning of each value.

    A table rather than a sentence: the value set is what a reader scans for,
    and the default row answers the question that immediately follows it.
    A labelled key whose rule is a range rather than an enum takes its rows
    from the labels, which the builder holds equal to the admitted set.
    """
    labels = rec.get('value_labels') or {}
    vals = (rec.get('value_checks') or {}).get('enum')
    if not vals and labels:
        vals = [int(v) for v in labels]
    if not vals:
        return []
    default = str(rec['default'])
    L = [indent + '.. list-table::',
         indent + '   :widths: %s' % ('15 20 65' if labels else '20 80'),
         indent + '   :header-rows: 1',
         '',
         indent + '   * - value',
         indent + '     - status']
    if labels:
        L.append(indent + '     - meaning')
    for v in vals:
        L.append(indent + '   * - ``%s``' % v)
        L.append(indent + '     - %s'
                 % ('default' if str(v) == default else 'permitted'))
        if labels:
            L.append(indent + '     - %s' % rst_escape(labels[str(v)]))
    L.append('')
    return L


def mask_digits_text(md, code, esc):
    """A binary mask's digits in one phrase: the face of each digit in
    order, then the meaning of 1 and of 0.  `code` sets a digit in the
    target markup's code face and `esc` escapes a label for it."""
    lab = md['labels']
    return '%s, each digit %s (%s) or %s (%s)' % (
        ' '.join(md['order']), code('1'), esc(lab['1']), code('0'),
        esc(lab['0']))


def rst_required_section(S, P):
    """The required-key section, generated from ``required_logic``.

    check_inputs.f enforces four distinct kinds of rule and a deck author has
    to satisfy all four, so the page states all four in one place instead of
    leaving them scattered over the per-key entries.
    """
    rl = S['required_logic']
    L = []
    w = L.append
    head = 'Required and conditionally required keys'
    w(head)
    w('-' * len(head))
    w('')
    for ln in rst_wrap(
            'A deck that omits a key the following rules require is refused by '
            '``check_inputs.f`` before the first step. The per-key entries '
            'below repeat each rule beside its key; this section is the whole '
            'set in one place.'):
        w(ln)
    w('')

    sub = 'Always required (%d keys)' % len(rl['unconditional_required'])
    w(sub)
    w('~' * len(sub))
    w('')
    for ln in rst_key_list(rl['unconditional_required']):
        w(ln)
    w('')

    sub = 'Required under a condition (%d rules)' % len(rl['promote'])
    w(sub)
    w('~' * len(sub))
    w('')
    for ln in rst_wrap(
            'Each rule promotes its keys to required as soon as the condition '
            'holds; at any other setting the keys are optional.'):
        w(ln)
    w('')
    for d in rl['promote']:
        item = '%s: required when %s' % (
            ', '.join('``%s``' % x for x in d['labels']), rst_literal(d['when']))
        if d.get('note'):
            item += ' (%s)' % md_to_rst(d['note'])
        for ln in rst_bullet(item):
            w(ln)
    w('')

    sub = 'Group rules'
    w(sub)
    w('~' * len(sub))
    w('')
    for ln in rst_wrap(
            'These rules count members of a group rather than name one key, so '
            'no single entry below can carry them.'):
        w(ln)
    w('')
    groups = ([('at least one of', g) for g in rl['at_least_one_of']]
              + [('exactly one of', g) for g in rl['exactly_one_of']])
    for kind, g in groups:
        item = '%s %s' % (kind, ' / '.join('``%s``' % x for x in g['group']))
        if g.get('when'):
            item += ', when %s' % rst_literal(g['when'])
        if g.get('note'):
            item += ' -- %s' % md_to_rst(g['note'])
        for ln in rst_bullet(item):
            w(ln)
    w('')
    for ln in rst_wrap(
            'The exclusions below bound the same groups from the other side: '
            'setting two members of one of these is refused, so a group that '
            'also appears above is satisfied by exactly one member.'):
        w(ln)
    w('')
    for g in rl['mutually_exclusive']:
        item = 'not both %s' % ' and '.join('``%s``' % x for x in g['group'])
        if g.get('when'):
            item += ', when %s' % rst_literal(g['when'])
        if g.get('note'):
            item += ' -- %s' % md_to_rst(g['note'])
        for ln in rst_bullet(item):
            w(ln)
    w('')
    return L


def background_file_items(S):
    """[(name, text)]: the file-derived fields of the schema's background_file
    section and its derived header rows, each as one line of prose with the
    markup left to the caller (`name` is the identifier to set as code)."""
    bf = S.get('background_file') or {}
    out = []
    for name, f in (bf.get('fields') or {}).items():
        out.append((name, 'one of %s, from %s' % (
            ', '.join(str(v) for v in f['values']), f['from'])))
    for name, d in (S.get('derived_header_rows') or {}).items():
        out.append((name, '(%s%s) %s' % (
            d['kind'], ', ' + d['units'] if d.get('units') else '',
            d.get('notes') or d.get('description', ''))))
    return out


BACKGROUND_FILE_INTRO = (
    'Every run that builds a background reads `{file}` from its run directory; '
    'its line 1 and preamble are read before the deck check, so the rules of '
    'the solver keyed on the file read fields of the file, not deck keys. A '
    "rule's condition may name these fields beside the deck keys; the "
    'validator fills them from the staged file and states a rule whose verdict '
    'depends on them as could not check where none is staged. The file is '
    'specified in `{spec}`. The two derived header rows are formed by the '
    'program, carried by the checkpoint header and compared at a restart; a '
    'deck line naming one meets the rule for a key that names no parameter.')


def rst_text(S, P):
    """The whole ``parameter_reference.rst`` page as one string."""
    L = []
    w = L.append
    title = 'Parameter reference (generated)'
    w('.. _warmx-parameter-reference:')
    w('')
    w('=' * len(title))
    w(title)
    w('=' * len(title))
    w('')
    w('.. %s by' % RST_SENTINEL)
    w('   skill/stages/case-setup/scripts/gen_catalog.py -- do not hand-edit')
    w('   this page; change the schema and regenerate it.')
    w('')

    counts = {}
    for rec in P.values():
        counts[rec['audience']] = counts.get(rec['audience'], 0) + 1
    for ln in rst_wrap(
            'This page is the complete reference for the %d keys the '
            '``warmx.inp`` parser recognises: for each one its audience tier, '
            'type, default, whether it is required, its units, what it does, '
            'and the constraints the solver enforces. It is generated from the '
            'authoritative schema '
            '(``skill/stages/case-setup/warmx_inp_schema.yaml``, which is '
            'itself built from ``set_labels.f`` and '
            '``check_inputs.f``), so every value below is the one the '
            'solver applies. Do not hand-edit the page: change the schema and '
            're-run ``skill/stages/case-setup/scripts/gen_catalog.py``.'
            % len(P)):
        w(ln)
    w('')
    for ln in rst_wrap(
            'Every key declares exactly one audience tier. The tier says who '
            'sets the key, not what it does:'):
        w(ln)
    w('')
    legend = S.get('audience_legend', {})
    for tier in ('user', 'expert', 'internal'):
        if tier not in legend:
            continue
        item = '**%s** (%d keys) -- %s' % (tier, counts.get(tier, 0),
                                             md_to_rst(legend[tier]))
        for ln in rst_bullet(item):
            w(ln)
    w('')
    for ln in rst_wrap(
            ':doc:`configuring` describes the anatomy of a deck -- the leading '
            'comment block, the family sections in the order used below, and '
            'the tier blocks inside each family -- and the two ways to produce '
            'one. :doc:`input` is the narrative treatment of the keys a '
            'typical case sets, with worked examples. This page is the '
            'exhaustive list behind both, and its section order is the record '
            'order of a generated deck.'):
        w(ln)
    w('')

    L += rst_required_section(S, P)

    bf = S.get('background_file') or {}
    if bf:
        head = 'The background file and the derived header rows'
        w(head)
        w('-' * len(head))
        w('')
        for ln in rst_wrap(md_to_rst(BACKGROUND_FILE_INTRO.format(
                file=bf['file'], spec=bf['specification']))):
            w(ln)
        w('')
        for name, text in background_file_items(S):
            for ln in rst_bullet('``%s``: %s' % (name, md_to_rst(text))):
                w(ln)
        w('')

    for title_f, names in FAMILIES:
        head = rst_escape(title_f)
        w(head)
        w('-' * max(len(head), 4))
        w('')
        intro = S.get('family_intros', {}).get(title_f)
        if intro:
            for ln in rst_wrap(md_to_rst(intro)):
                w(ln)
            w('')
        for tier, _head, group in by_tier(P, names):
            sub = TIER_TITLE[tier]
            w(sub)
            w('~' * len(sub))
            w('')
            for n in group:
                rec = P[n]
                w('``%s``' % n)
                arr = (' array[%d]' % rec['array_size']
                       if rec['array_size'] > 1 else '')
                dflt = rec['default'] if rec['default'] != 'NONE' else 'none'
                badge = ['%s' % tier, '%s%s' % (rec['kind'], arr),
                         'default ``%s``' % dflt,
                         MARKER_WORD[req_marker(rec).strip()]]
                if rec.get('units'):
                    badge.append('units %s' % md_to_rst(rec['units']))
                w('   %s' % ' | '.join(badge))
                w('')
                desc = md_to_rst(rec.get('description'))
                if desc:
                    for ln in rst_wrap(desc, indent='   '):
                        w(ln)
                    w('')
                fields = []
                rng = range_prose(rec.get('value_checks'))
                if rng:
                    fields += rst_field('Range', rng)
                if rec.get('mask_digits'):
                    fields += rst_field('Digits', mask_digits_text(
                        rec['mask_digits'], lambda s: '``%s``' % s,
                        rst_escape))
                cons = rec.get('constraints') or []
                if cons:
                    fields += rst_field('Constraints',
                                        '; '.join(md_to_rst(c) for c in cons))
                if rec.get('notes'):
                    fields += rst_field('Notes', md_to_rst(rec['notes']))
                if rec.get('required_condition'):
                    fields += rst_field('When required',
                                        md_to_rst(rec['required_condition']))
                if rec.get('fixed_on_restart'):
                    fields += rst_field(
                        'Restart', 'fixed -- a restart leg may not change it')
                if rec.get('semantics_provenance') == 'doc_only':
                    fields += rst_field(
                        'Provenance',
                        'semantics from the documentation only, unverified in '
                        'the source (C2)')
                if fields:
                    L += fields
                    w('')
                L += enum_table(rec)
    while L and L[-1] == '':
        L.pop()
    return '\n'.join(L) + '\n'


def rst_output_path():
    """Where main() writes the RST page.

    The two artifacts are a pair, and a caller that redirects one of them is
    redirecting the render (a test rendering into a temporary directory, so the
    suite never writes into the working tree).  Redirecting RST_OUT selects the
    path outright; redirecting only OUT carries the RST page along to the same
    directory, so a single redirect can never leave half the pair pointed at the
    committed doc/ tree -- which would let a stale page be rewritten in place
    instead of failing its identity check.
    """
    if os.path.abspath(RST_OUT) != _RST_COMMITTED:
        return RST_OUT
    if os.path.abspath(OUT) != _OUT_COMMITTED:
        return os.path.join(os.path.dirname(os.path.abspath(OUT)),
                            os.path.basename(_RST_COMMITTED))
    return RST_OUT



def _emit(path, text):
    """Write `text` to `path`; under --check compare instead and exit 1 on
    drift, writing nothing (the build_schema.py --check idiom)."""
    if '--check' in sys.argv[1:]:
        cur = open(path).read() if os.path.isfile(path) else None
        if cur != text:
            print('DRIFT: %s differs from a fresh generation' % path)
            sys.exit(1)
        print('OK: %s matches a fresh generation' % path)
        return
    with open(path, 'w') as f:
        f.write(text)
    print('wrote %s' % path)

def main():
    S = load_schema()
    P = S['parameters']
    orphans = uncategorized(P)
    if orphans:
        print('ERROR: %d schema parameter(s) belong to no family in FAMILIES: %s'
              % (len(orphans), ', '.join(orphans)))
        sys.exit(1)
    L = []
    w = L.append
    w('# WARM-X `warmx.inp` parameter catalog')
    w('')
    w('<!-- %s by stages/case-setup/scripts/gen_catalog.py -- DO NOT hand-edit. -->' % SENTINEL)
    w('')
    w('This catalog is **generated from the authoritative schema** '
      '(`stages/case-setup/warmx_inp_schema.yaml`), the single source of truth for '
      'every `warmx.inp` parameter\'s type, default, required-ness, and constraints. '
      'Do not re-declare parameter structure anywhere else; edit the schema and '
      'regenerate.')
    w('')
    w('> **Audience: the staged agent tooling under `skill/`.** In that workflow a '
      'deck is expanded from a confirmed case spec by `scripts/gen_deck.py` (the '
      'two axes -> flags) and then checked by `scripts/validate_deck.py`; this '
      'catalog is the reference those stages resolve a parameter against, not a '
      'deck source to copy records from. A person authoring `warmx.inp` directly '
      'is a first-class workflow too -- follow '
      '`doc/source/user/configuring.rst` for the deck anatomy and '
      '`doc/source/user/parameter_reference.rst` for the same parameter records '
      'rendered in the user manual -- and may read this catalog freely.')
    w('')
    w('**Legend.** `REQ` always required · '
      '`req?` conditionally required (see *when*) · `opt` optional · '
      '`[C2]` semantics known from docs only (unverified in source). All %d '
      'parameters exist in the solver input table (C1), and each declares one '
      'audience tier (see below); inside every functional group the rows are '
      'ordered `user`, then `expert`, then `internal`.' % len(P))
    w('')
    w('## Parser rules (violating these silently corrupts the deck)')
    w('')
    pr = S['parser']
    w('- keyword in column %s, value in column %s -- the deck convention. Spaces, '
      'tabs and **commas** are field separators, so leading whitespace is only a '
      'separator and the solver parses an indented keyword too'
      % (pr['keyword_column'], pr['value_column']))
    w('- `#` is a comment **only** as the first character of a line')
    w('- a **record holds at most %d fields and %d stored characters** '
      '(`split_line`): %s' % (pr['max_record_elements'], pr['max_record_chars'],
                              pr['record_limit_note']))
    w('- a **blank / whitespace-only line terminates the whole scan** -- never leave one inside the deck')
    w('- a keyword with **no value field** is refused (the parse stops); on a scalar '
      'line the text after the value is ignored, but see the array shorthand below')
    w('- values are read by an **unguarded Fortran list-directed read**: a field the '
      'read cannot interpret terminates the run rather than warning')
    w('- multiplier suffixes on values (**lower case only**): '
      + ', '.join('`%s`=x%d' % (k, v) for k, v in pr['multiplier_suffixes'].items()))
    w('- array shorthand: `%s` -- **every field containing a digit** is read as the '
      'next element, digit-free fields are skipped, and surplus fields warn and are '
      'dropped, so a trailing description on such a line must contain no digit'
      % pr['plural_s_array_shorthand'])
    w('- unknown keywords: %s' % pr['unknown_keyword_behavior'])
    w('')
    w('## Audience tiers')
    w('')
    w('Every parameter declares exactly one tier. The tier says **who sets the key**, '
      'not what it does: it is an interface contract carried beside the parameter '
      'prose, and the solver has no consumer for it.')
    w('')
    legend = S.get('audience_legend', {})
    counts = {}
    for rec in P.values():
        counts[rec['audience']] = counts.get(rec['audience'], 0) + 1
    for tier in ('user', 'expert', 'internal'):
        if tier in legend:
            w('- **`%s`** (%d parameters) -- %s' % (tier, counts.get(tier, 0), legend[tier]))
    w('')
    w('## Required-logic summary')
    w('')
    rl = S['required_logic']
    w('- **Always required (%d):** %s' % (len(rl['unconditional_required']),
                                          ', '.join('`%s`' % x for x in rl['unconditional_required'])))
    w('- **At least one of:** ' + '; '.join('%s' % ' / '.join('`%s`' % x for x in g['group']) for g in rl['at_least_one_of']))
    w('- **%d conditional `required_if` promotions** -- see each parameter\'s *when* below.' % len(rl['promote']))
    w('')
    bf = S.get('background_file') or {}
    if bf:
        w('## The background file and the derived header rows')
        w('')
        w(BACKGROUND_FILE_INTRO.format(file=bf['file'], spec=bf['specification']))
        w('')
        for name, text in background_file_items(S):
            w('- `%s`: %s' % (name, text))
        w('')
    w('## Slice (2-D) diagnostic output')
    w('')
    sd = S['slice_diagnostic']
    w('- XY @ altitude: `%s` (real, metres), up to %d'
      % (sd['xy_at_altitude']['real_array'], sd['xy_at_altitude']['max_planes']))
    w('- XZ @ y: `%s` (real, metres), up to %d'
      % (sd['xz_at_y']['real_array'], sd['xz_at_y']['max_planes']))
    w('- YZ @ x: `%s` (real, metres), up to %d'
      % (sd['yz_at_x']['real_array'], sd['yz_at_x']['max_planes']))
    w('- fields: %s' % sd['fields'])
    w('- %s' % sd['activation_rule'])
    w('- cadence: %s' % sd['cadence'])
    w('- v1 envelope: %s' % sd['v1_envelope'])
    w('')
    w('## Parameters by functional group')
    w('')
    shown = set()
    family_of_key = {}
    intros = S.get('family_intros', {})
    for title, names in FAMILIES:
        w('### %s' % title)
        w('')
        intro = intros.get(title)
        if intro:
            w(intro)
            w('')
        w('| parameter | type | default | req | audience | impact | purpose | constraints |')
        w('|---|---|---|---|---|---|---|---|')
        for _tier, _head, group in by_tier(P, names):
            for n in group:
                rec = P[n]
                shown.add(n)
                family_of_key[n] = title
                arr = '[%d]' % rec['array_size'] if rec['array_size'] > 1 else ''
                typ = ('%s%s' % (rec['kind'], arr))
                default = rec['default'] if rec['default'] != 'NONE' else '—'
                mk = req_marker(rec).strip()
                cond = rec.get('required_condition') or ''
                cons = '; '.join(rec.get('constraints', []))
                if rec.get('value_checks'):
                    cons = (cons + ' ' if cons else '') + '`%s`' % rec['value_checks']
                if rec.get('value_labels'):
                    cons = (cons + ' — ' if cons else '') + '*values:* ' + '; '.join(
                        '`%s` %s' % (v, lab) for v, lab in rec['value_labels'].items())
                if rec.get('mask_digits'):
                    cons = (cons + ' — ' if cons else '') + '*digits:* ' + mask_digits_text(
                        rec['mask_digits'], lambda s: '`%s`' % s, str)
                if cond:
                    cons = (cons + ' — ' if cons else '') + '*when:* %s' % cond
                c2 = ' [C2]' if rec.get('semantics_provenance') == 'doc_only' else ''
                desc = rec.get('description', '') + c2
                units = (' (%s)' % rec['units']) if rec.get('units') else ''
                w('| `%s` | %s | %s | %s | %s | %s | %s%s | %s |'
                  % (n, typ, default, mk, rec['audience'],
                     rec['impact_class'].replace('_', ' '), desc, units, cons or '—'))
        w('')

    # The internal index: one place to see every override the generator never
    # authors on its own, with the family that owns it.
    w('## Internal controls (override only)')
    w('')
    w('These %d parameters are implementation choices, calibrated coefficients, '
      'decomposition details, reproducibility and profiling instruments, or '
      'restart-assembly mechanics. A deck carries one only as an explicit '
      'override: the defaults are the certified values, the case-setup dialogue '
      'never elicits them, and `gen_deck.py` emits one only when the case spec '
      'names it. `validate_deck.py` reports any that a deck sets, as an '
      'informational note.'
      % sum(1 for r in P.values() if r['audience'] == 'internal'))
    w('')
    w('| parameter | family | purpose |')
    w('|---|---|---|')
    for n in sorted(P):
        if P[n]['audience'] != 'internal':
            continue
        w('| `%s` | %s | %s |'
          % (n, family_of_key.get(n, '—'), one_line(P[n].get('description'))))
    w('')

    text = '\n'.join(L) + '\n'
    _emit(OUT, text)

    rst_out = rst_output_path()
    _emit(rst_out, rst_text(S, P))
    print('parameters documented: %d / %d' % (len(shown), len(P)))


if __name__ == '__main__':
    main()
