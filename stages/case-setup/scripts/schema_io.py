#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
schema_io.py  --  load the authoritative warmx.inp schema.

This is the ONE place to read warmx_inp_schema.yaml. It is import-safe from any
stage (Phase 2's run-gate deck_check.py imports it instead of hard-coding a
second parameter list). Mirrors the assimilation stage's load_registry() pattern:
yaml.safe_load with a graceful fallback -- here the fallback reads the committed
JSON mirror (warmx_inp_schema.json) so the schema still loads without PyYAML.

Usage:
    from schema_io import load_schema, get_parameters, is_known_label
    S = load_schema()
    params = S['parameters']            # dict name -> record
"""
import os, json

HERE = os.path.dirname(os.path.abspath(__file__))
CASE_DIR = os.path.dirname(HERE)
DEFAULT_YAML = os.path.join(CASE_DIR, 'warmx_inp_schema.yaml')
DEFAULT_JSON = os.path.join(CASE_DIR, 'warmx_inp_schema.json')

_CACHE = {}


def load_schema(path=None):
    """Load and return the schema dict. Tries YAML (PyYAML); on ImportError or a
    missing YAML file, falls back to the committed JSON mirror."""
    key = path or DEFAULT_YAML
    if key in _CACHE:
        return _CACHE[key]
    data = None
    yaml_path = path or DEFAULT_YAML
    try:
        import yaml  # noqa
        if os.path.exists(yaml_path):
            with open(yaml_path) as f:
                data = yaml.safe_load(f)
    except ImportError:
        data = None
    if data is None:
        json_path = DEFAULT_JSON if (path is None or path.endswith('.yaml')) \
            else (path[:-5] + '.json' if path.endswith('.yaml') else path)
        if not os.path.exists(json_path):
            raise RuntimeError(
                'warmx_inp schema not found: install PyYAML to read %s, or '
                'regenerate the JSON mirror via build_schema.py (%s missing).'
                % (yaml_path, json_path))
        with open(json_path) as f:
            data = json.load(f)
    _CACHE[key] = data
    return data


# -- convenience accessors (stable API for downstream consumers) -------------
def get_parameters(path=None):
    return load_schema(path)['parameters']


def get_required_logic(path=None):
    return load_schema(path)['required_logic']


def label_record(params, name):
    """The record of the solver label `name` in the schema parameters `params`
    ({base: record}, the schema's 'parameters'), or None: the one statement of
    the label rule.  The labels are the scalars and the elements <base>1..<base>N
    of an array (set_labels.f expands each array to its elements, with no
    leading zero), matched case-insensitively and exactly
    (param_reader.f read_params()): a scalar by its name first, then an
    element by its array's base; a bare array base, an element written with a
    leading zero and an element past the array's end name no label.  The plural
    <base>s of a list line is not a label; the deck parser handles it."""
    import re
    low = name.lower()
    for base, rec in params.items():
        if rec.get('array_size', 1) <= 1 and base.lower() == low:
            return rec
    for base, rec in params.items():
        n = rec.get('array_size', 1)
        if n > 1:
            m = re.match(r'^%s([1-9]\d*)$' % re.escape(base.lower()), low)
            if m and int(m.group(1)) <= n:
                return rec
    return None


def _label_record(name, path=None):
    """The schema record of the solver label `name` in the schema at `path`
    (default the checkout's), or None (label_record())."""
    return label_record(get_parameters(path), name)


def is_known_label(name, path=None):
    """True if `name` is a solver label: a scalar, or an array element
    <base><n> with 1 <= n <= array_size written without a leading zero."""
    return _label_record(name, path) is not None


def type_of(name, path=None):
    """'real' | 'integer' | None for a scalar or array-element label."""
    rec = _label_record(name, path)
    return rec['kind'] if rec else None


if __name__ == '__main__':
    S = load_schema()
    P = S['parameters']
    print('schema_version:', S['schema_version'])
    print('parameters:', len(P))
    print('unconditional required:', len(S['required_logic']['unconditional_required']))
    print('is_known_label(slc_xy_z3):', is_known_label('slc_xy_z3'))
    print('is_known_label(slc_xy_z):', is_known_label('slc_xy_z'))
    print('type_of(cfl0):', type_of('cfl0'), '/ type_of(Nx):', type_of('Nx'))
