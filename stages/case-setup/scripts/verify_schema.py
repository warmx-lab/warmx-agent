#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
verify_schema.py  --  code-enforced consistency check of warmx_inp_schema.yaml
against the WARM-X source (set_labels.f).  This is the C1 guard: it INDEPENDENTLY
re-parses the parser table and asserts the committed schema's structural facts
(label set, kind, array_size, default, base-required, fixed-on-restart) match:
the deck keys against 'parameters', the derived header rows (drv(i)=T, which a
deck may not state) against 'derived_header_rows'.

Exit 0 = schema is consistent with source.  Exit 1 = drift (prints every diff).

Run:  python3 verify_schema.py
Env:  WARMX_SRC overrides the source tree, by default the src/ of the checkout
      this file belongs to (a landing worktree checks its own set_labels.f);
      set_labels.f is found below it by its base name (src_tree.py).
"""
import os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(
    os.path.join(HERE, '..', '..', '..', 'warmx', 'scripts')))
import src_tree  # noqa: E402

SRC = src_tree.env_root()
# A tree that lacks the file is a SourceError naming it; with no tree at all
# the join is kept, and reading it fails on the absent file.
SET_LABELS = (src_tree.path('set_labels.f', SRC) if os.path.isdir(SRC)
              else os.path.join(SRC, 'set_labels.f'))

sys.path.insert(0, HERE)
from schema_io import load_schema  # noqa


def parse_set_labels(path=SET_LABELS):
    """Independent re-parse (NOT importing build_schema) so this is a true check."""
    rows = {}
    block = None
    for idx, ln in enumerate(open(path).read().splitlines(), 1):
        if 'List reals first' in ln and block is None:
            block = 'real'; continue
        if 'Integers below this line' in ln and block == 'real':
            block = 'integer'; continue
        if 'n_inputs = i-1' in ln:
            break
        m = re.search(r"lab\(i\)\s*=\s*'([^']+)'", ln)
        if not m or block is None:
            continue
        raw = m.group(1)
        adv = re.search(r"i\s*=\s*i\s*\+\s*(\d+)", ln)
        n = int(adv.group(1)) if adv else 1
        req = 'req(i)=F' not in ln
        fix = 'fix(i)=F' not in ln
        drv = 'drv(i)=T' in ln
        vm = re.search(r"val\(i\)\s*=\s*([^\s;]+)", ln)
        val = vm.group(1) if vm else 'NONE'
        if val == 'huge':
            val = '1.0e+20'
        base = re.sub(r'\(\d+\)', '', raw)
        rows[base] = dict(kind=block, array_size=n, default=val,
                          base_required=req, fixed_on_restart=fix,
                          derived=drv, line=idx)
    return rows


def main():
    allrows = parse_set_labels()
    src = {n: r for n, r in allrows.items() if not r['derived']}
    drv = {n: r for n, r in allrows.items() if r['derived']}
    S = load_schema()
    P = S['parameters']
    D = S.get('derived_header_rows', {})
    errors = []

    for n in sorted(set(drv) ^ set(D)):
        errors.append('derived header row %s: %s' % (
            n, 'missing from the schema' if n in drv else 'not drv(i)=T in set_labels.f'))
    for n in sorted(set(drv) & set(D)):
        s, d = drv[n], D[n]
        for key, sk in (('kind', 'kind'), ('array_size', 'array_size'),
                        ('header_fill', 'default'),
                        ('fixed_on_restart', 'fixed_on_restart')):
            if str(d.get(key)) != str(s[sk]):
                errors.append('derived %s: %s %r != %r' % (n, key, d.get(key), s[sk]))

    src_names, sch_names = set(src), set(P)
    for n in sorted(src_names - sch_names):
        errors.append('MISSING from schema: %s (set_labels.f:%d)' % (n, src[n]['line']))
    for n in sorted(sch_names - src_names):
        errors.append('EXTRA in schema (not a real label): %s' % n)

    for n in sorted(src_names & sch_names):
        s, p = src[n], P[n]
        if s['kind'] != p['kind']:
            errors.append('%s: kind %s != %s' % (n, p['kind'], s['kind']))
        if s['array_size'] != p['array_size']:
            errors.append('%s: array_size %s != %s' % (n, p['array_size'], s['array_size']))
        if str(s['default']) != str(p['default']):
            errors.append('%s: default %r != %r' % (n, p['default'], s['default']))
        if s['fixed_on_restart'] != p['fixed_on_restart']:
            errors.append('%s: fixed_on_restart %s != %s' % (n, p['fixed_on_restart'], s['fixed_on_restart']))
        # base-required from set_labels must equal schema 'required'
        if s['base_required']:
            ok = (p['required'] is True)
            if not ok:
                errors.append('%s: set_labels base-required but schema required=%s' % (n, p['required']))
        else:
            # not base-required: schema must be required=False (may carry required_if)
            if p['required'] is True:
                errors.append('%s: schema marks required=True but set_labels has req(i)=F' % n)

    n_real = sum(v['array_size'] for v in src.values() if v['kind'] == 'real')
    n_int = sum(v['array_size'] for v in src.values() if v['kind'] == 'integer')
    print('source: %d labels (%d real + %d integer scalars = %d)'
          % (len(src), n_real, n_int, n_real + n_int))
    print('schema: %d parameters, %d derived header rows' % (len(P), len(D)))
    if S['meta']['label_count'] != len(src):
        errors.append('meta.label_count %s != source %d' % (S['meta']['label_count'], len(src)))
    if S['meta']['total_scalar_count'] != n_real + n_int:
        errors.append('meta.total_scalar_count %s != source %d'
                      % (S['meta']['total_scalar_count'], n_real + n_int))

    if errors:
        print('\nFAIL: %d discrepancies vs source:' % len(errors))
        for e in errors:
            print('  -', e)
        sys.exit(1)
    print('\nOK: schema is byte-consistent with set_labels.f for all structural fields. [C1]')


if __name__ == '__main__':
    main()
