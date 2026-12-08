"""The requestable output-field codes of the product streams: the schema
enums of ``slc_field`` and ``sub_field`` against the output registry and
the deck check's acceptance (issue #418).

``build_schema.py --check`` regenerates the schema from the same
hand-encoded enum it compares against, so a registry code the deck check
admits but the enum omits is invisible to it: a deck requesting the code
passes the solver and fails ``validate_deck.py``.  This test pins the
three statements to each other:

* every code in the schema enums (0 excepted) is a registry code;
* the enums carry exactly the classes the deck check admits -- the
  neutral core 1-19 (code 8 is refused by its own rule), the ionosphere
  block 21-29, the prescribed background column 36-40 and the solver's
  electrodynamic outputs 44-53 (issue #751) -- and nothing
  the writers append themselves (the eddy triplet 31-33) or the volume
  extractor alone produces (34-35);
* the deck check's own admission literals for the two lists name the
  same upper bounds.
"""

import json
import os
import re

import src_tree

HERE = os.path.dirname(os.path.abspath(__file__))
CASE = os.path.dirname(HERE)

SCHEMA = os.path.join(CASE, 'warmx_inp_schema.json')
REGISTRY = os.path.join(CASE, 'field_registry.json')

EXPECTED = (set([0]) | set(range(1, 20)) | set(range(21, 30)) | set(range(36, 41))
            | set(range(44, 54)))


def _registry_codes():
    with open(REGISTRY) as fh:
        reg = json.load(fh)
    items = reg['fields'] if isinstance(reg, dict) and 'fields' in reg else reg
    return set(int(e['code']) for e in items)


def _schema_enum(name):
    with open(SCHEMA) as fh:
        schema = json.load(fh)
    params = schema['parameters'] if 'parameters' in schema else schema
    entry = params[name]
    checks = entry.get('value_checks') or entry.get('checks') or entry
    enum = checks.get('enum') if isinstance(checks, dict) else None
    assert enum is not None, 'no enum for %s in the schema' % name
    return set(int(v) for v in enum)


def test_the_slice_enum_is_the_admitted_registry_set():
    enum = _schema_enum('slc_field')
    assert enum == EXPECTED, sorted(enum ^ EXPECTED)
    assert (enum - set([0])) <= _registry_codes()


def test_the_region_enum_matches_the_slice_enum():
    try:
        enum = _schema_enum('sub_field')
    except (KeyError, AssertionError):
        return                      # the region list carries no enum of its own
    assert enum == EXPECTED, sorted(enum ^ EXPECTED)


def test_the_deck_check_admits_the_same_bounds():
    with open(src_tree.path('check_inputs.f')) as fh:
        src = fh.read()
    # the slice list: <= 19, 21..29, 36..40
    assert 'slc_field(i) .le. 19' in src
    assert re.search(r'slc_field\(i\) \.ge\. 36 \.and\.\s*\n?\s*&?\s*slc_field\(i\) \.le\. 40', src)
    assert re.search(r'slc_field\(i\) \.ge\. 44 \.and\.\s*\n?\s*&?\s*slc_field\(i\) \.le\. 53', src)
    # the region list: > 29 refused unless 36..40 or 44..53
    assert re.search(r'sub_field\(n\) \.lt\. 36 \.or\.\s*\n?\s*&?\s*sub_field\(n\) \.gt\. 40', src)
    assert re.search(r'sub_field\(n\) \.lt\. 44 \.or\.\s*\n?\s*&?\s*sub_field\(n\) \.gt\. 53', src)


def test_the_new_codes_are_the_registry_ion_entries_outside_the_default():
    # 44-53 are registry ionosphere entries with the names and units of
    # output_registry.f, and the default list's admission never reaches them
    with open(REGISTRY) as fh:
        reg = json.load(fh)
    items = reg['fields'] if isinstance(reg, dict) and 'fields' in reg else reg
    by = dict((int(e['code']), e) for e in items)
    want = {44: ('E_x', 'V/m'), 45: ('E_y', 'V/m'), 46: ('E_z', 'V/m'),
            47: ('vExB_x', 'm/s'), 48: ('vExB_y', 'm/s'), 49: ('vExB_z', 'm/s'),
            50: ('fapp_x', 'N/m^3'), 51: ('fapp_y', 'N/m^3'), 52: ('fapp_z', 'N/m^3'),
            53: ('qapp', 'W/m^3')}
    for c, (name, units) in want.items():
        assert by[c]['name'] == name and by[c]['units'] == units, by[c]
        assert by[c]['availability'] == 'ionosphere', by[c]
    with open(src_tree.path('output_registry.f')) as fh:
        reg_src = fh.read()
    body = reg_src[reg_src.index('subroutine of_expand_default'):]
    body = body.split('end subroutine')[0]
    adm = _default_admission(body)
    assert adm[0] == set(range(1, 8)) | {9, 15, 19}, adm
    assert adm[1] == adm[0] | set(range(21, 30)), adm
    assert not adm[1] & set(range(44, 54)), adm


def _fortran_pred(expr):
    # a Fortran logical expression over `code` as a Python one (.and.
    # binds tighter than .or. in both languages)
    expr = re.sub(r'\n\s*&', ' ', expr)
    for f, p in (('.ge.', '>='), ('.le.', '<='), ('.eq.', '=='),
                 ('.ne.', '!='), ('.gt.', '>'), ('.lt.', '<'),
                 ('.and.', ' and '), ('.or.', ' or '), ('.not.', ' not ')):
        expr = expr.replace(f, p)
    return lambda code, e=expr: bool(eval(e, {}, {'code': code}))


def _default_admission(body):
    # evaluate the admission chain of of_expand_default() on the codes
    # 1-64: the branches `if( P1 ) then / continue`, `else if( P2 ) then /
    # if( iono_on .eq. 0 ) cycle`, `else / cycle`, so the set admitted is
    # P1 with the ionosphere off and P1 or P2 with it on.  A chain of
    # another shape fails here, before any set is compared.
    loop = body[body.index('do m=1, n_oftab'):]
    m = re.search(r'\bif\((.*?)\)\s*then\s*\n\s*continue\s*\n'
                  r'\s*else if\((.*?)\)\s*then\s*\n'
                  r'\s*if\( iono_on \.eq\. 0 \) cycle\s*\n'
                  r'\s*else\s*\n\s*cycle\s*\n\s*end if', loop, re.S)
    assert m, 'of_expand_default: the admission chain changed shape'
    p1, p2 = _fortran_pred(m.group(1)), _fortran_pred(m.group(2))
    codes = range(1, 65)
    off = set(c for c in codes if p1(c))
    on = set(c for c in codes if p1(c) or p2(c))
    return off, on
