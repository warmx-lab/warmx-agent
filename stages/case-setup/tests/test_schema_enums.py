"""The schema's hand-encoded value checks must accept every value the
documented enum_or_range lists.

A hand-encoded value check that lags the documented set refuses offline a
value the solver runs, and a required-key promotion keyed on that value can
then never be reached on a deck the validator calls valid (the manual-workflow
review found one such frozen enum).  A value the solver runs must never be
refused offline by a stale enum.
"""
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "scripts")))

import schema_io  # noqa: E402

P = schema_io.get_parameters()


def _enum_values(er):
    """The integer values of an enumerable enum_or_range -- 'a|b|c',
    'a,b,c (not ...)' or '{a, b, c}' -- or None for a range ('>0') or free
    text."""
    if not er:
        return None
    head = er.split(" (")[0].strip().strip("{}")
    toks = [t.strip() for t in re.split(r"[|,]", head) if t.strip()]
    vals = []
    for tok in toks:
        try:
            vals.append(int(tok))
        except ValueError:
            return None
    return vals or None


WITH_ENUM = sorted(name for name, p in P.items()
                   if isinstance(p.get("value_checks"), dict)
                   and "enum" in p["value_checks"])
CASES = [n for n in WITH_ENUM if _enum_values(P[n].get("enum_or_range")) is not None]
UNPARSED = [n for n in WITH_ENUM if n not in CASES]


@pytest.mark.parametrize("name", CASES)
def test_value_check_enum_accepts_every_documented_value(name):
    documented = set(_enum_values(P[name]["enum_or_range"]))
    accepted = set(P[name]["value_checks"]["enum"])
    refused = sorted(documented - accepted)
    assert not refused, ("%s: enum_or_range lists %s but the value check "
                         "refuses them" % (name, refused))
    undocumented = sorted(accepted - documented)
    assert not undocumented, ("%s: the value check accepts %s but "
                              "enum_or_range does not list them"
                              % (name, undocumented))


def test_the_sweep_covers_every_enumerable_value_check():
    """Every parameter with a value-check enum is swept unless its
    enum_or_range is a range or prose; the exceptions are listed so a new
    unparsed form cannot silently drop a parameter from the sweep."""
    assert "i_spline" in CASES and "iubc_z1" in CASES
    assert len(CASES) >= 83, (len(CASES), UNPARSED)
    assert len(UNPARSED) <= 10, UNPARSED
