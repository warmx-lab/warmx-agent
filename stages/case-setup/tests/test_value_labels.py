"""The value labels of enumerated deck keys and the digit meaning of binary
masks (issue #724).

An ``_enrichment.json`` entry may carry ``value_labels`` -- one short label
per value the key's rule admits, each citing in ``src`` the routine the value
selects -- or, on a binary mask key, ``mask_digits``.  ``build_schema.build()``
holds them to one contract, stated in its section 6 and in step 5 of
``doc/source/developer/parameters.rst``:

  * complete or absent: the label keys equal the admitted set the machine
    rule states (``admitted_values()``), so a change of a labelled key's
    admitted set refuses the build until the labels follow;
  * one plain line per label, unchanged by the source scrubber, so the
    emitted string is the authored one in both catalogs and in the report;
  * the citations stay out of the artifacts, which carry the strings alone;
  * every violation is collected and the build refuses naming each key.

The arms below exercise the builder and the catalog renderer on inputs that
can regress: the committed schema's structure, the additivity of the fields
(stripping them reproduces the schema without them), each refusal on a
planted enrichment, and the value table of the reference page.
"""
import copy
import json

import pytest

import build_schema as B
import gen_catalog
import schema_io


def _P():
    return schema_io.get_parameters()


def _labelled():
    return {n: r for n, r in _P().items()
            if "value_labels" in r or "mask_digits" in r}


# --------------------------------------------------------------------------
# the committed schema: structure and census
# --------------------------------------------------------------------------
# The census, written out deliberately: the generated artifacts are repaired
# by a regeneration, so they cannot report a label map removed or added; this
# literal can only be repaired by a person editing it.  Labelling a further
# key or changing a labelled key's admitted set is legitimate -- update the
# numbers in the same landing that edits _enrichment.json.
EXPECTED_LABELLED_KEYS = 64
EXPECTED_LABELLED_VALUES = 226
EXPECTED_MASK_KEYS = {"i_sponge", "i_iono_sponge"}


def test_the_label_census_matches_the_pinned_literal():
    got = _labelled()
    values = sum(len(r.get("value_labels", {})) for r in got.values())
    masks = {n for n, r in got.items() if "mask_digits" in r}
    assert (len(got), values, masks) == (
        EXPECTED_LABELLED_KEYS, EXPECTED_LABELLED_VALUES, EXPECTED_MASK_KEYS), (
        "the value-label census moved: %d keys, %d values, masks %s; update "
        "the literals in this file in the landing that edits _enrichment.json"
        % (len(got), values, sorted(masks)))


def test_every_label_map_lists_the_admitted_values_in_rule_order():
    for name, rec in _P().items():
        if "value_labels" not in rec:
            continue
        want = [str(v) for v in B.admitted_values(rec)]
        assert list(rec["value_labels"]) == want, name


def test_every_committed_label_is_one_plain_line_within_the_bounds():
    for name, rec in _labelled().items():
        labels = list(rec.get("value_labels", {}).values())
        labels += list(rec.get("mask_digits", {}).get("labels", {}).values())
        for lab in labels:
            assert B._label_problem(lab) is None, (name, lab)
            assert len(lab) <= B.LABEL_MAX_CHARS, (name, lab)


def test_every_mask_record_names_each_digit_face_once():
    for name, rec in _P().items():
        if "mask_digits" not in rec:
            continue
        md = rec["mask_digits"]
        width = int(B._MASK_WIDTH.match(rec["enum_or_range"]).group(1))
        assert rec.get("compare_as") == "string_exact", name
        assert len(md["order"]) == width == len(set(md["order"])), name
        assert list(md["labels"]) == ["0", "1"], name


def test_no_citation_reaches_the_artifacts():
    """The record carries the label strings alone: no src field and no
    <file>.f <routine>() text inside a label."""
    for name, rec in _labelled().items():
        blob = json.dumps({k: rec[k] for k in ("value_labels", "mask_digits")
                           if k in rec})
        assert '"src"' not in blob, name
        assert not B._SYMBOL_SITE.search(blob), name


def test_the_legend_states_both_fields():
    legend = schema_io.load_schema()["meta"]["value_labels_legend"]
    assert "value_labels" in legend and "mask_digits" in legend


# --------------------------------------------------------------------------
# additivity: the labels change no other field of the schema
# --------------------------------------------------------------------------
def _enrichment_with(tmp_path, mutate):
    doc = json.load(open(B.ENRICH))
    mutate(doc["enrichment"])
    path = tmp_path / "_enrichment.json"
    path.write_text(json.dumps(doc))
    return str(path)


def _strip(enrichment):
    for e in enrichment.values():
        e.pop("value_labels", None)
        e.pop("mask_digits", None)


def test_stripping_the_labels_reproduces_the_schema_without_them(tmp_path,
                                                                  monkeypatch):
    monkeypatch.setattr(B, "ENRICH", _enrichment_with(tmp_path, _strip))
    bare, _missing = B.build()
    want = copy.deepcopy(schema_io.load_schema())
    want["meta"].pop("value_labels_legend")
    for rec in want["parameters"].values():
        rec.pop("value_labels", None)
        rec.pop("mask_digits", None)
    bare["meta"].pop("value_labels_legend")
    assert json.loads(json.dumps(bare)) == want


# --------------------------------------------------------------------------
# refusals: each malformed map refuses the build, naming its key
# --------------------------------------------------------------------------
def _drop_value(e):
    e["i_cfl"]["value_labels"].pop("1")


def _add_value(e):
    e["i_cfl"]["value_labels"]["2"] = {"label": "capped step",
                                       "src": "step_sequence.f stage_stats_dt()"}


def _noncanonical_key(e):
    vl = e["i_cfl"]["value_labels"]
    vl["01"] = vl.pop("1")


def _long_label(e):
    e["i_cfl"]["value_labels"]["0"]["label"] = "x" * (B.LABEL_MAX_CHARS + 1)


def _aside(e):
    e["i_cfl"]["value_labels"]["0"]["label"] = "fixed step (dt0)"


def _trailing_period(e):
    e["i_cfl"]["value_labels"]["0"]["label"] = "fixed step dt0."


def _markup(e):
    e["i_cfl"]["value_labels"]["0"]["label"] = "fixed step `dt0`"


def _no_routine(e):
    e["i_cfl"]["value_labels"]["0"]["src"] = "step_sequence.f"


def _unverified(e):
    e["i_cfl"]["value_labels"]["0"]["unverified"] = "meaning not read"


def _real_key(e):
    e["cfl0"]["value_labels"] = {"1": {"label": "unit Courant number",
                                       "src": "step_sequence.f stage_stats_dt()"}}


def _separator(e):
    e["i_cfl"]["value_labels"]["0"]["label"] = "fixed step; dt0"


def _short_mask_order(e):
    e["i_sponge"]["mask_digits"]["order"] = ["x1", "x2", "y1", "y2", "z1"]


REFUSALS = [
    ("i_cfl", _drop_value, "no label for admitted value(s) 1"),
    ("i_cfl", _add_value, "does not admit: 2"),
    ("i_cfl", _noncanonical_key, "not a canonical decimal integer"),
    ("i_cfl", _long_label, "exceeds %d characters" % B.LABEL_MAX_CHARS),
    ("i_cfl", _aside, "parenthetical aside"),
    ("i_cfl", _trailing_period, "ends in punctuation"),
    ("i_cfl", _markup, "markup character"),
    ("i_cfl", _separator, "the catalog's value separator"),
    ("i_cfl", _no_routine, "src must cite"),
    ("i_cfl", _unverified, "unresolved meaning"),
    ("cfl0", _real_key, "admits no finite set"),
    ("i_sponge", _short_mask_order, "order must name the 6 faces"),
]


@pytest.mark.parametrize("key, mutate, why", REFUSALS,
                         ids=[m.__name__.lstrip("_") for _k, m, _w in REFUSALS])
def test_a_malformed_label_map_refuses_the_build(tmp_path, monkeypatch, key,
                                                  mutate, why):
    monkeypatch.setattr(B, "ENRICH", _enrichment_with(tmp_path, mutate))
    with pytest.raises(SystemExit) as exc:
        B.build()
    msg = str(exc.value)
    assert "value labels refused" in msg
    assert any(line.strip().startswith(key) and why in line
               for line in msg.splitlines()), msg


def test_every_violation_is_reported_in_one_refusal(tmp_path, monkeypatch):
    def both(e):
        _drop_value(e)
        _short_mask_order(e)
    monkeypatch.setattr(B, "ENRICH", _enrichment_with(tmp_path, both))
    with pytest.raises(SystemExit) as exc:
        B.build()
    msg = str(exc.value)
    assert "i_cfl: no label" in msg and "i_sponge: mask_digits" in msg


# --------------------------------------------------------------------------
# the value table of the reference page
# --------------------------------------------------------------------------
def test_a_labelled_enum_renders_the_three_column_table():
    rec = {"default": 1, "value_checks": {"enum": [0, 1]},
           "value_labels": {"0": "fixed step dt0", "1": "adaptive step at cfl0"}}
    assert gen_catalog.enum_table(rec) == [
        "   .. list-table::",
        "      :widths: 15 20 65",
        "      :header-rows: 1",
        "",
        "      * - value",
        "        - status",
        "        - meaning",
        "      * - ``0``",
        "        - permitted",
        "        - fixed step dt0",
        "      * - ``1``",
        "        - default",
        "        - adaptive step at cfl0",
        "",
    ]


def test_an_unlabelled_enum_keeps_the_two_column_table():
    rec = {"default": 0, "value_checks": {"enum": [0, 1]}}
    assert gen_catalog.enum_table(rec) == [
        "   .. list-table::",
        "      :widths: 20 80",
        "      :header-rows: 1",
        "",
        "      * - value",
        "        - status",
        "      * - ``0``",
        "        - default",
        "      * - ``1``",
        "        - permitted",
        "",
    ]


def test_a_labelled_range_key_takes_its_rows_from_the_labels():
    rec = {"default": 0, "value_checks": {"min": -1, "max": 1},
           "value_labels": {"-1": "a", "0": "b", "1": "c"}}
    rows = [ln.strip() for ln in gen_catalog.enum_table(rec)
            if ln.strip().startswith("* - ``")]
    assert rows == ["* - ``-1``", "* - ``0``", "* - ``1``"]


def test_the_label_text_is_escaped_for_rst():
    rec = {"default": 0, "value_checks": {"enum": [0]},
           "value_labels": {"0": "ramp over t_force_"}}
    assert "        - ramp over t_force\\_" in gen_catalog.enum_table(rec)


def test_the_mask_phrase_names_each_face_and_both_digits():
    md = {"order": ["x1", "x2"], "labels": {"0": "no sponge", "1": "sponge"}}
    assert gen_catalog.mask_digits_text(md, lambda s: "<%s>" % s, str) == (
        "x1 x2, each digit <1> (sponge) or <0> (no sponge)")
