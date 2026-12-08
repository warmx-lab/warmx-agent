#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
check_single_source.py  --  guard the single-source-of-truth invariant.

FAILS (exit 1) if any skill file OTHER than the schema source-of-truth (and its
generated outputs) re-declares warmx.inp parameter STRUCTURE -- i.e. a second
typed parameter list/catalog. This is the code-enforced gate the Phase-2 refactor
demanded: parameter type/default/required/constraints live in exactly one place
(warmx_inp_schema.yaml, built by build_schema.py from the solver source).

What it flags:
  * the retired hardcoded identifiers (INT_KEYS / FLOAT_KEYS / STRING_KEYS /
    KNOWN_KEYS / TIER_B) anywhere outside the allow-list
  * a Markdown table with a Default/Required/Type column whose rows are warmx
    labels (a re-declared catalog) -- unless the file is GENERATED from the schema
  * a Python file (outside the allow-list) that hardcodes a big collection of
    warmx label names (>= threshold distinct quoted labels)

Allowed to define/show structure: the schema files, the builder + its enrichment,
schema_io, and the schema-CONSUMING scripts (they import schema_io, not a copy),
plus any file carrying the 'GENERATED from warmx_inp_schema' sentinel.

Separately, BASELINE names the label collections the heuristic reports that are
not catalogs at all -- a citation pin-token table and test fixtures -- each with
its reason.  With those named the verdict is binary again: any NEW collection
literal of labels fails, rather than moving a permanently red count by one.

Run: python3 check_single_source.py    (exit 0 = single source intact)
"""
import os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, HERE)
from schema_io import load_schema

LABELS = set(load_schema()['parameters'])
SENTINEL = 'GENERATED from warmx_inp_schema'
RETIRED = ('INT_KEYS', 'FLOAT_KEYS', 'STRING_KEYS', 'KNOWN_KEYS', 'TIER_B')
PY_LABEL_THRESHOLD = 10     # this many labels in ONE collection literal = a 2nd list
MD_ROW_THRESHOLD = 6

# files allowed to define or directly mirror the schema structure
ALLOW = {
    'stages/case-setup/warmx_inp_schema.yaml',
    'stages/case-setup/warmx_inp_schema.json',
    'stages/case-setup/scripts/build_schema.py',
    'stages/case-setup/scripts/_enrichment.json',
    'stages/case-setup/scripts/schema_io.py',
    'stages/case-setup/scripts/verify_schema.py',
    'stages/case-setup/scripts/gen_template.py',
    'stages/case-setup/scripts/gen_catalog.py',
    'stages/case-setup/scripts/gen_deck.py',
    'stages/case-setup/scripts/validate_deck.py',
    'stages/case-setup/scripts/model_io.py',
    'stages/case-setup/scripts/check_single_source.py',
    'warmx/scripts/deck_check.py',     # consumer: imports schema_io (verified below)
}
# BASELINE: literals that the label-collection heuristic reports but that are
# NOT a second parameter catalog.  Each carries the reason it is exempt, so the
# check has a BINARY verdict again: with the baseline named, any NEW collection
# literal of labels fails, instead of moving a count from N to N+1 in a report
# that has been red long enough to read as background (issue #281 review).
# A path listed here that no longer trips the heuristic is reported as a stale
# entry -- printed, not failed, so removing a fixture cannot turn the gate red.
BASELINE = {
    'stages/case-setup/scripts/citation_rules.py':
        'the citation pin-token table: the label names appear inside solver '
        'source TOKENS being pinned (e.g. "i_coriolis .ne. 0"), not as a typed '
        'parameter list -- there is no type, default or requirement here',
    'stages/validate/tests/test_reflect_diff.py':
        'a deck skeleton built inside a test fixture, not a catalog: the values '
        'are the fixture\'s own mesh, never a declaration of defaults',
    'stages/case-setup/tests/test_case_model_postures.py':
        'the posture-key assertion fixture: the keys a certified posture fixes '
        'are written out DELIBERATELY so the test pins them independently of '
        'the case model it checks',
    'stages/case-setup/tests/test_spec_tooling_postures.py':
        'the same posture-key assertion fixture on the intake/run-gate side',
    'stages/case-setup/tests/test_audience_tiers.py':
        'the internal-tier CENSUS pin (issue #308): the internal-tier label '
        'names are written out deliberately so a re-tier must be edited by a '
        'person -- it declares no type, default or requirement, and the '
        'regenerated artifacts remain the structural source',
}

SKIP_DIRS = {'.git', '__pycache__', 'test', 'examples'}
QUOTED = re.compile(r'["\']([A-Za-z_]\w*)["\']')


def rel(p):
    return os.path.relpath(p, SKILL).replace(os.sep, '/')


def iter_files():
    for root, dirs, files in os.walk(SKILL):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for fn in files:
            if fn.endswith(('.py', '.md', '.inp')):
                yield os.path.join(root, fn)


def max_literal_labels(text):
    """Largest number of distinct schema labels inside a SINGLE collection literal
    ( = {...} / = [...] / = (...) ). Targets a re-added INT_KEYS-style typed list
    while ignoring labels scattered across formulas or small family-keyed sets."""
    best, worst = 0, ''
    pairs = {'{': '}', '[': ']', '(': ')'}
    for m in re.finditer(r'=\s*([\{\[\(])', text):
        oc = m.group(1); cc = pairs[oc]
        depth, k = 0, m.end() - 1
        while k < len(text):
            if text[k] == oc:
                depth += 1
            elif text[k] == cc:
                depth -= 1
                if depth == 0:
                    break
            k += 1
        span = text[m.end() - 1:k + 1]
        labels = {x for x in QUOTED.findall(span) if x in LABELS}
        if len(labels) > best:
            best, worst = len(labels), span[:60]
    return best, worst


def check_md_catalog(text):
    """Return True if the file has a Markdown table re-declaring param structure."""
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        if '|' in ln and re.search(r'\bdefault\b', ln, re.I) and \
                re.search(r'\b(type|required|req)\b', ln, re.I):
            # count following rows whose first cell is a schema label
            rows = 0
            for nxt in lines[i + 2:]:
                if '|' not in nxt:
                    break
                cell = nxt.split('|')[1].strip().strip('`')
                if cell in LABELS:
                    rows += 1
            if rows >= MD_ROW_THRESHOLD:
                return True
    return False


def main():
    violations = []
    baseline_hit = set()
    deck_check_imports = False
    for path in iter_files():
        r = rel(path)
        try:
            text = open(path, encoding='utf-8', errors='replace').read()
        except OSError:
            continue
        if r == 'warmx/scripts/deck_check.py' and 'import schema_io' in text:
            deck_check_imports = True
        if r in ALLOW or SENTINEL in text:
            continue
        # 1. retired hardcoded identifiers
        for ident in RETIRED:
            if re.search(r'\b%s\b' % ident, text):
                violations.append('%s: re-introduces retired typed list `%s`' % (r, ident))
        # 2. markdown catalog re-declaration
        if r.endswith('.md') and check_md_catalog(text):
            violations.append('%s: Markdown table re-declares parameter structure '
                              '(type/default/required) -- generate it from the schema instead' % r)
        # 3. python file hardcoding a big collection literal of labels
        if r.endswith('.py'):
            n, span = max_literal_labels(text)
            if n >= PY_LABEL_THRESHOLD:
                if r in BASELINE:
                    baseline_hit.add(r)
                else:
                    violations.append('%s: a collection literal hardcodes %d warmx labels '
                                      '(a second parameter list, near `%s...`) -- consume schema_io instead'
                                      % (r, n, span))

    if not deck_check_imports:
        violations.append('warmx/scripts/deck_check.py does NOT import schema_io '
                          '(the run gate must consume the schema, not a private list)')

    print('SINGLE-SOURCE CHECK: scanned skill for duplicate parameter lists')
    for r in sorted(baseline_hit):
        print('  baseline (exempt): %s -- %s' % (r, BASELINE[r]))
    for r in sorted(set(BASELINE) - baseline_hit):
        print('  NOTE: stale baseline entry %s no longer trips the check -- '
              'remove it from BASELINE' % r)
    if violations:
        print('  FAIL: %d violation(s):' % len(violations))
        for v in violations:
            print('    - %s' % v)
        return 1
    print('  PASS: parameter structure lives only in the schema (+ generated outputs).')
    return 0


if __name__ == '__main__':
    sys.exit(main())
