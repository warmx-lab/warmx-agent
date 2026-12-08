#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
deck_annotate.py  --  rewrite a hand-written warmx.inp into the ONE deck
anatomy, without changing a single value the solver reads.

The anatomy is the annotated template's, which gen_deck.py also emits, so a
hand-authored deck and a generated one read the same way:

    <leading narrative / provenance comment block>
    # --- FAMILY ---                     (gen_template.FAMILIES, in order)
    #   case note: <this deck's own note about the family>
    <case records>
    # expert controls:
    <expert records>
    # internal controls (override only):
    <internal records>
    ...

Each record keeps ONE inline comment -- the author's own text when the source
line carries one, otherwise the schema's trimmed purpose statement -- and a
record the schema requires under THIS deck's own flag values is tagged '[REQ]'
right after the '#'.  Records are formatted by gen_template.deck_record, the
stage's one clamp-safe record emitter (issue #212), so an annotated record can
never overrun the reader's 30-field / 200-character buffers.

A literal '[REQ]', '[req?]' or '[opt]' at the head of an author's
comment is read as this tool's own marker (it is recomputed from the deck's
flags), never kept as text; a comment line written ABOVE a record travels
with the record above it, and the tool prints a note when that record and the
one the comment preceded are emitted under different families.  A file is
read and written as bytes (latin-1), so a non-ASCII character in a comment
round-trips unchanged; only ASCII is load-bearing for the solver.

WHAT IS PRESERVED, AND HOW THAT IS PROVEN.  The tool re-emits the RAW value
token the author wrote (never a reparsed number: 'i_sponge 000001', '100k' and
'1.0e-6' survive verbatim) and reads a record's inline comment as the raw
remainder of the source line after the value token -- a string slice, never a
rejoin of the tokenizer's output, because a comma is a field separator to the
reader but punctuation to the author.  Two verification arms then run on the
emitted text BEFORE anything is written, and either one failing discards the
output:

  A. validate_deck.parse_deck's {keyword: value} map is identical, with no
     duplicate, no parse failure and no new warning; and
  B. the multiset of (canonical keyword, raw value token) pairs is identical --
     arm A alone cannot see a value NOTATION rewrite, because parse_deck
     returns numbers.

Refusals (exit 1, nothing written) cover every input whose raw tokens cannot be
trusted or replayed: a parse failure, a duplicate keyword (parse_deck resolves
first-wins, the solver last-wins), an interior blank line (it terminates the
solver's scan, so annotating it would bring the records behind it back
into the scan), an
unknown keyword, a '<placeholder>' value, an indented keyword, a
missing trailing newline, and a deck with no leading comment block (the
provenance header is authored, never synthesised).

An author comment longer than one record is emitted shortened, with the
COMPLETE text on the following column-1 '#' line -- which the reader consumes
without storing -- so no text the author wrote is lost; that pair is folded
back into one comment on the next pass, which is what keeps the rewrite
idempotent.  Schema-derived prose is NOT continued that way: the untrimmed
description lives in warmx-inp-parameters.md, the lookup surface by design.

Usage:
    deck_annotate.py <warmx.inp> [-o out.inp] [--mesh grid.inp] [--check]

    -o out.inp   write the annotated deck there (out.inp may be the input
                 itself: the file is replaced atomically).  Default: stdout.
    --mesh       validate against this mesh deck as well, and require the
                 validator's verdict to be unchanged.
    --check      write nothing; exit 0 when the input is ALREADY in the
                 anatomy byte for byte, 1 when it is not (the drift gate).

Exit: 0 ok / already in the anatomy ; 1 refused, or --check found a difference ;
      2 verification mismatch (output discarded) ; 3 usage or I/O error.
"""
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import schema_io                                                      # noqa: E402
import validate_deck as vd                                            # noqa: E402
import gen_deck                                                       # noqa: E402
# The anatomy's own vocabulary: FAMILIES/by_tier place a record, deck_record
# formats it (the one clamp-safe emitter), CUT_MARK marks a shortened comment.
from gen_template import (CUT_MARK, FAMILIES, FORMER_TITLES,         # noqa: E402
                          TIER_HEADS, by_tier, deck_record, family_of)

# One spelling for both deck emitters: gen_deck writes a case note from
# the spec's `case_notes` block, this module preserves one a hand-authored
# deck already carries.
CASE_NOTE = gen_deck.CASE_NOTE
CONT_MARK = '#   '                    # a carried author-comment remainder
_TIER_HEADINGS = set(h for _t, h in TIER_HEADS if h)
_BANNER_OPEN = '# --- '
# the required-ness markers the deck emitters write right after the '#'
_TAG = re.compile(r'^\[(?:REQ|req\?|opt)\]\s*')


class Refused(Exception):
    """The input is one deck_annotate will not rewrite; the message names the
    line and says why."""


# --------------------------------------------------------------------------
# reading
# --------------------------------------------------------------------------
def banner_text(line):
    """The title carried by a '# --- TITLE ---' family banner, or None.

    The closing ' ---' is optional: a shipped deck carries an unterminated
    banner whose text spills onto the following comment lines.  The generated
    header's rule line ('# ' + '-'*74) is NOT a banner -- it has no space after
    the third dash -- so the leading block is never cut short by it.
    """
    if not line.startswith(_BANNER_OPEN):
        return None
    t = line[len(_BANNER_OPEN):].rstrip()
    if t.endswith('---'):
        t = t[:-3].rstrip()
    return t


def banner_residue(text, title):
    """The case-specific remainder of a deck's own banner text, measured
    against the canonical family title it is replaced by.

    A shipped banner is usually the canonical title plus a note about THIS case
    ('GRID & GEOMETRY (single zone)'), and that note is the part worth keeping.
    Leading words the two titles share are dropped, and a remainder that only
    restates words of the canonical title ('MISC' under 'RESTART & MISC')
    carries nothing and is dropped as well.  Punctuation is ignored on both
    sides so 'INITIAL CONDITION: warm bubble' still matches 'INITIAL
    CONDITION / ...' for two words.
    """
    def norm(w):
        return re.sub(r'^\W+|\W+$', '', w).lower()

    tw, cw = text.split(), title.split()
    k = 0
    while k < len(tw) and k < len(cw) and norm(tw[k]) == norm(cw[k]):
        k += 1
    res = ' '.join(tw[k:]).strip()
    if not res:
        return ''
    known = set(norm(w) for w in cw)
    if all(norm(w) in known or not norm(w) for w in res.split()):
        return ''
    return res


def _elem_index(key, base):
    if base != key and re.search(r'\d+$', key):
        return int(re.match(r'.*?(\d+)$', key).group(1))
    return 0


def read_deck(path):
    """(leading_block, records, pending) read from the RAW lines.

    A record carries its keyword in schema-canonical case, the raw value token
    exactly as written, its one inline comment, and any column-1 '#' lines that
    follow it (which continue it and travel with it).  `pending` is the banner /
    note text seen since the last banner, waiting for the record whose family
    it belongs to.
    """
    P = schema_io.get_parameters()
    with open(path, encoding='latin-1') as f:
        text = f.read()
    if not text.endswith('\n'):
        raise Refused('%s: the file does not end with a newline -- the reader '
                      'drops its last record' % os.path.basename(path))
    lines = text.split('\n')
    lines.pop()                                   # the trailing empty field
    base = os.path.basename(path)

    # The leading block ends at the first record OR the first family banner,
    # whichever comes first: 7 of the 13 shipped decks put a banner immediately
    # under their header, and a naive 'every leading # line' rule emits that
    # banner twice.
    lead, i = [], 0
    while i < len(lines) and lines[i].startswith('#') \
            and banner_text(lines[i]) is None:
        lead.append(lines[i])
        i += 1

    records, pending, last = [], [], None
    seen = {}
    for j in range(i, len(lines)):
        line, n = lines[j], j + 1
        if vd._SEPS.sub('', line) == '':
            raise Refused('%s:%d: blank line -- it terminates the solver\'s '
                          'scan, so every record below it is invisible'
                          % (base, n))
        if line.startswith('#'):
            bt = banner_text(line)
            if last is not None and (bt is not None or line.startswith(CASE_NOTE)
                                     or line.rstrip() in _TIER_HEADINGS):
                last['closed'] = True             # a family/tier boundary follows
            if bt is not None:
                pending.append(('banner', bt))
                last = None
            elif line.rstrip() in _TIER_HEADINGS:
                last = None                       # regenerated by the emitter
            elif line.startswith(CASE_NOTE):
                pending.append(('note', line[len(CASE_NOTE):].strip()))
                last = None
            elif last is not None:
                last['cont'].append(line)
            else:
                txt = line.lstrip('#').strip()
                # a near-miss banner ('#--- TITLE ---', '# ---TITLE---') is a
                # banner, not a note: it would otherwise become a permanent
                # case note carrying the dashes
                mb = re.match(r'^-{2,}\s*(.*?)\s*(?:-{2,})?$', txt)
                if mb and mb.group(1):
                    pending.append(('banner', mb.group(1)))
                else:
                    pending.append(('note', txt))
            continue
        if line[:1].isspace():
            raise Refused('%s:%d: keyword indented past column 1' % (base, n))
        toks = [t for t in vd._SEPS.split(line) if t]
        if len(toks) < 2:
            raise Refused('%s:%d: keyword %r carries no value token'
                          % (base, n, toks[0] if toks else ''))
        kw, val = toks[0], toks[1]
        if kw.startswith('<') or val.startswith('<'):
            raise Refused('%s:%d: unfilled placeholder %r' % (base, n, line.strip()))
        # the author's own comment: after '#' when there is one, else the RAW
        # remainder of the line after the value token (a slice, never a rejoin --
        # the tokenizer's separators include the comma, which is punctuation here)
        if '#' in line:
            com = line.split('#', 1)[1].strip()
        else:
            m = re.match(r'^' + re.escape(kw) + r'[ \t,\r]+'
                         + re.escape(val) + r'(.*)$', line)
            com = m.group(1).strip() if m else ''
        # a required-ness tag on the source line is this tool's own marker, not
        # the author's text: it is recomputed from the deck's flags below
        com = _TAG.sub('', com, count=1)
        # plural-'s' array shorthand: every digit-bearing field is an element,
        # and a comment word on such a line is indistinguishable from element
        # data, so the line is carried through verbatim as one record.
        mp = re.match(r'^(.*?)s$', kw, re.I)
        pbase = vd._schema_name(mp.group(1)) if mp else None
        plural = bool(pbase) and P.get(pbase, {}).get('array_size', 1) > 1
        ckw = pbase + 's' if plural else vd.canon(kw)
        bn = pbase if plural else vd.base_name(ckw)
        if bn not in P:
            raise Refused('%s:%d: %r is not a warmx.inp keyword -- it has '
                          'no family, tier or description'
                          % (base, n, kw))
        if ckw in seen:
            raise Refused('%s:%d: keyword %r repeats line %d -- the solver '
                          'takes the LAST occurrence, the deck tools the '
                          'first' % (base, n, kw, seen[ckw]))
        seen[ckw] = n
        fam = family_of(bn)
        if fam is None:
            raise Refused('%s:%d: %r belongs to no family in FAMILIES'
                          % (base, n, bn))
        rec = {'ckw': ckw, 'base': bn, 'val': val, 'com': com, 'raw': line,
               'plural': plural, 'elem': _elem_index(ckw, bn), 'cont': [],
               'closed': False,
               'fam': fam, 'line': n, 'pending': pending}
        pending = []
        records.append(rec)
        last = rec
    return lead, records, pending


# --------------------------------------------------------------------------
# emitting
# --------------------------------------------------------------------------
def _fold_carried_remainder(rec, tag):
    """(comment, continuation lines) with a remainder line this tool wrote on
    an earlier pass folded back into the one comment it stands for.

    An author comment too long for one record is emitted shortened (ending in
    CUT_MARK) with the COMPLETE text on the following column-1 '#' line, which
    the reader consumes without storing.  Read back as 'shortened comment +
    continuation line' that pair would re-shorten the already shortened text,
    so it is folded -- which is what makes the rewrite idempotent.  The fold is
    taken only when re-emitting the candidate REPRODUCES the pair exactly, so
    an author comment that merely ends in an ellipsis, or a continuation line
    the author wrote, is never mistaken for this tool's own remainder.
    """
    com, cont = rec['com'], rec['cont']
    if not (com.endswith(CUT_MARK.strip()) and cont
            and cont[0].startswith(CONT_MARK)):
        return com, cont
    cand = cont[0][len(CONT_MARK):].strip()
    probe, rest = deck_record(rec['ckw'], rec['val'], '', units=None,
                              extra=cand, tag=tag)
    plain, _ = deck_record(rec['ckw'], rec['val'], '', units=None,
                           extra=com, tag=tag)
    if rest == cand and probe == plain:
        return cand, cont[1:]
    return com, cont


def emit(lead, records, req):
    """The annotated deck as a list of lines."""
    P = schema_io.get_parameters()
    out = list(lead)
    notes, bucket = {}, {}
    for r in records:
        bucket.setdefault(r['fam'], []).append(r)
        for kind, txt in r['pending']:
            if kind == 'banner':
                got = banner_residue(txt, r['fam'])
                # a canonical title of ANY family, current or former (an
                # orphaned, misplaced or renamed banner), is regenerated by
                # the emitter, never a case note
                if got and any(banner_residue(txt, t2) == ''
                               for t2 in [t for t, _n in FAMILIES]
                               + list(FORMER_TITLES)):
                    got = ''
            else:
                got = txt
            if got and got not in notes.setdefault(r['fam'], []):
                notes[r['fam']].append(got)
    for title, names in FAMILIES:
        grp = bucket.get(title)
        if not grp:
            continue
        out.append('# --- %s ---' % title)
        for txt in notes.get(title, []):
            out.append(CASE_NOTE + txt)
        here = [n for n in names if any(r['base'] == n for r in grp)]
        for _tier, head, group in by_tier(P, here):
            if head:
                out.append(head)
            for bn in group:
                for r in sorted((x for x in grp if x['base'] == bn),
                                key=lambda x: x['elem']):
                    out.extend(record_lines(r, P, req))
    return out


def record_lines(rec, P, req):
    """The emitted line(s) for one record: the record itself, any carried
    remainder, then the comment lines that continue it."""
    if rec['plural']:
        return [rec['raw']] + rec['cont']         # verbatim: elements and all
    tag = '[REQ]' if (rec['ckw'] in req or rec['base'] in req) else ''
    com, cont = _fold_carried_remainder(rec, tag)
    if com:
        # the author's text, appended verbatim (units=None: the schema's unit
        # marker belongs to schema prose, not to a sentence the author wrote)
        line, rest = deck_record(rec['ckw'], rec['val'], '', units=None,
                                 extra=com, tag=tag)
    else:
        sch = P[rec['base']]
        line, rest = deck_record(rec['ckw'], rec['val'],
                                 sch.get('description', ''),
                                 units=sch.get('units'), tag=tag)
        rest = ''                                 # full prose lives in the catalog
    return [line] + ([CONT_MARK + rest] if rest else []) + cont


# --------------------------------------------------------------------------
# verification
# --------------------------------------------------------------------------
def token_multiset(records):
    """The (canonical keyword, raw value token) pairs -- arm B's subject.  A
    plural line contributes its whole raw text, because its elements are
    fields of that one line."""
    return sorted((r['ckw'], r['raw'] if r['plural'] else r['val'])
                  for r in records)


def verify(src, out, src_records):
    """(ok, message). Arm A: parse_deck's map, duplicates, failures and
    warnings. Arm B: the raw-token multiset. Both are hard gates."""
    a, b = vd.parse_deck(src), vd.parse_deck(out)
    if b['fails']:
        return False, 'the annotated deck does not parse: %s' % b['fails'][0]
    if b['dups']:
        return False, 'the annotated deck repeats %s' % ', '.join(b['dups'])
    new = [w for w in b['warns'] if _msg(w) not in set(_msg(x) for x in a['warns'])]
    if new:
        return False, 'the annotated deck draws a new warning: %s' % new[0]
    if a['present'] != b['present']:
        only_a = sorted(set(a['present']) - set(b['present']))
        only_b = sorted(set(b['present']) - set(a['present']))
        diff = [(k, a['present'][k], b['present'][k])
                for k in sorted(set(a['present']) & set(b['present']))
                if a['present'][k] != b['present'][k]]
        return False, ('arm A: the parsed map changed (lost %s / gained %s / '
                       'changed %s)' % (only_a[:4], only_b[:4], diff[:4]))
    _lead, out_records, _pending = read_deck(out)
    if token_multiset(src_records) != token_multiset(out_records):
        sa, sb = token_multiset(src_records), token_multiset(out_records)
        bad = [p for p in sa if p not in sb][:4] + [p for p in sb if p not in sa][:4]
        return False, 'arm B: a raw value token changed: %s' % bad
    return True, 'arms A and B agree'


def _msg(w):
    """A warning with its file:line prefix removed, so the two texts compare
    across a rewrite that moved the record."""
    return w.split(': ', 1)[1] if ': ' in w else w


# --------------------------------------------------------------------------
def annotate_text(path):
    """(text, records) -- the annotated deck for `path`, unverified."""
    lead, records, pending = read_deck(path)
    if pending:
        raise Refused('%s: comment text after the last record (%r) has no '
                      'family to move to' % (os.path.basename(path),
                                             pending[0][1][:50]))
    if not lead:
        raise Refused('%s: the deck has no leading comment block -- author one '
                      '(what the case is, where it came from) before '
                      'annotating' % os.path.basename(path))
    for i, r in enumerate(records[:-1]):
        nxt = records[i + 1]
        if r['cont'] and not r['closed'] and nxt['fam'] != r['fam']:
            sys.stderr.write('note: the comment lines written after %s stay '
                             'with that record; %s, the record they preceded, '
                             'is emitted under another family -- move them '
                             'below it if they introduced it\n'
                             % (r['ckw'], nxt['ckw']))
    req = gen_deck.required_set(vd.parse_deck(path)['present'])
    return '\n'.join(emit(lead, records, req)) + '\n', records


def run(path, out_path=None, mesh=None, check=False):
    src = open(path, encoding='latin-1').read()
    if out_path and os.path.islink(out_path):
        raise Refused('%s is a symbolic link -- annotate its target, or write '
                      'to another path' % out_path)
    pd = vd.parse_deck(path)
    if pd['fails']:
        raise Refused('%s' % pd['fails'][0])
    if pd['dups']:
        raise Refused('duplicate keyword(s): %s' % ', '.join(pd['dups']))
    if pd['placeholders']:
        raise Refused('unfilled placeholder: %s' % pd['placeholders'][0])
    text, records = annotate_text(path)
    if check:
        if text == src:
            sys.stderr.write('%s: already in the deck anatomy\n' % path)
            return 0
        sys.stderr.write('%s: NOT in the deck anatomy (re-run '
                         'deck_annotate.py -o %s)\n' % (path, path))
        return 1
    if out_path:
        # a fresh name beside the target (never a predictable path a symbolic
        # link could pre-empt), so the final rename is atomic on one filesystem
        fd, tmp = tempfile.mkstemp(prefix='.annotate.', suffix='.tmp',
                                   dir=os.path.dirname(os.path.abspath(out_path)))
        os.close(fd)
    else:
        fd, tmp = tempfile.mkstemp(prefix='deck_annotate.', suffix='.inp')
        os.close(fd)
    with open(tmp, 'w', encoding='latin-1') as f:
        f.write(text)
    try:
        ok, why = verify(path, tmp, records)
        if ok:
            # the validator's verdict must be the same set of findings (their
            # file:line prefixes move with the records), with or without a mesh
            # both read the staged inputs beside the deck, not beside the copy
            st = vd.staged_inputs(path)
            st_copy = dict(st)          # validate() records the files it applied on
            fa, wa = vd.validate(path, mesh, staged=st)
            fb, wb = vd.validate(tmp, mesh, staged=st_copy)
            if (sorted(set(map(_msg, fa))) != sorted(set(map(_msg, fb))) or
                    sorted(set(map(_msg, wa))) != sorted(set(map(_msg, wb)))):
                ok, why = False, ('the validator verdict changed: %d/%d -> %d/%d '
                                  '(violations/warnings)' % (len(fa), len(wa),
                                                             len(fb), len(wb)))
        if not ok:
            sys.stderr.write('VERIFICATION FAILED, nothing written: %s\n' % why)
            return 2
        if out_path:
            if os.path.exists(out_path):
                shutil.copymode(out_path, tmp)
            os.replace(tmp, out_path)
            tmp = None
            sys.stderr.write('wrote %s (%s)\n' % (out_path, why))
        else:
            # bytes, not the locale codec: the deck round-trips as latin-1
            out = getattr(sys.stdout, 'buffer', None)
            if out is not None:
                out.write(text.encode('latin-1'))
            else:
                sys.stdout.write(text)
    finally:
        if tmp and os.path.exists(tmp):
            os.remove(tmp)
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ('-h', '--help'):
        sys.stdout.write(__doc__)
        return 0 if argv else 3
    out, mesh, check, args, i = None, None, False, [], 0
    while i < len(argv):
        a = argv[i]
        if a in ('-o', '--out') and i + 1 < len(argv):
            out = argv[i + 1]
            i += 2
        elif a == '--mesh' and i + 1 < len(argv):
            mesh = argv[i + 1]
            i += 2
        elif a == '--check':
            check = True
            i += 1
        else:
            args.append(a)
            i += 1
    if len(args) != 1:
        sys.stderr.write('usage: deck_annotate.py <warmx.inp> [-o out.inp] '
                         '[--mesh grid.inp] [--check]\n')
        return 3
    try:
        return run(args[0], out, mesh, check)
    except Refused as e:
        sys.stderr.write('REFUSED: %s\n' % e)
        return 1
    except (OSError, IOError) as e:
        sys.stderr.write('deck_annotate: %s\n' % e)
        return 3


if __name__ == '__main__':
    sys.exit(main())
