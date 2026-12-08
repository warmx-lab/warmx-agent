"""A solver parameter that restates a deck label's default equals it.

Recurring task: a named constant of a solver module whose value is, by its
stated origin, the default of a deck label in set_labels.f.  set_labels.f
uses no module and its defaults are literals that build_schema.py parses
(the schema, the validator and the generated headers read them), so the
constant cannot be read there by name; this test is the single comparison
that keeps the two equal.  Each row of MIRRORS names the label, the source
file of the parameter and the parameter's name.

  * ipot_tol / ion_potential.f ipot_eta_cert (issue #1050): the ceiling of
    the potential solve's backward error, max(ipot_tol, ipot_eta_cert), is
    the certified accuracy of the default exit tolerance.

The comparison reads both texts live; a planted change of either text must
make the same comparison fail.
"""
import re

import build_schema as B
import src_tree

MIRRORS = [
    ("ipot_tol", "ion_potential.f", "ipot_eta_cert"),
]


def _param_value(text, name):
    """The literal of ``real, parameter :: <name> = <literal>`` in text."""
    vals = re.findall(r"(?im)^\s+real\s*,\s*parameter\s*::\s*%s\s*=\s*"
                      r"([0-9.eEdD+-]+)" % re.escape(name), text)
    assert len(vals) == 1, (name, vals)
    return float(vals[0].lower().replace("d", "e"))


def _label_default(path, label):
    rows = {r["name"]: r["default"] for r in B.parse_set_labels(path)}
    assert label in rows, label
    return float(rows[label])


def _mirrored(labels_path, src_text, label, name):
    return _label_default(labels_path, label) == _param_value(src_text,
                                                              name)


def test_each_mirror_equals_its_label_default():
    for label, fname, name in MIRRORS:
        text = open(src_tree.path(fname)).read()
        assert _mirrored(B.SET_LABELS, text, label, name), (label, name)


def test_a_changed_label_default_fails_the_comparison(tmp_path):
    label, fname, name = MIRRORS[0]
    labels = open(B.SET_LABELS).read()
    pat = re.compile(r"(lab\(i\)='%s'[^\n]*val\(i\)=)([^\s;]+)"
                     % re.escape(label))
    assert len(pat.findall(labels)) == 1
    planted = tmp_path / "set_labels.f"
    planted.write_text(pat.sub(r"\g<1>3.0e-8", labels))
    text = open(src_tree.path(fname)).read()
    assert not _mirrored(str(planted), text, label, name)


def test_a_changed_parameter_fails_the_comparison():
    label, fname, name = MIRRORS[0]
    text = open(src_tree.path(fname)).read()
    planted = re.sub(r"(::\s*%s\s*=\s*)[0-9.eEdD+-]+" % re.escape(name),
                     r"\g<1>1.0e-9", text)
    assert planted != text
    assert not _mirrored(B.SET_LABELS, planted, label, name)
