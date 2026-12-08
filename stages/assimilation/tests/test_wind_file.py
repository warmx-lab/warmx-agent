"""Tests of wind_file.py, the Python reader and writer of background.neutral, and of
the two lattice readers of the stage's tools (plot_wind.py and
build_background.read_wind_file(), through read_lattice()).

Recurring task: every change of the reader, the writers, the specification
(skill/stages/assimilation/reference/background-neutral.md) or the corpus under
tests/fixtures/neutral/ is held here.

The strict reader is compared with expected.json (values stated by the corpus's closed
forms, written by build_corpus.py, which uses no reader or writer of the repository),
never with the writer: every known-value file returns its stated values bit for bit
(the composition between table nodes included, stated from build_corpus.py's own
transcription of spline_subs.f spline() and splint()), every malformed file stops with
its stated rule, its location text and its words.  The number classes, the order of
the rules within a tag line, the block's when= and f107= and the location texts are
also tested on hand-stated tokens and values of the specification.  The writers are
compared with the corpus bytes and with hand-stated values: a column written from a
file's tokens is that file, a lattice written from the arguments stated below and the
closed forms of the corpus is that file byte for byte, and a write of computed values
reads back to the same binary64 (or float32) bit for bit.
"""
import json
import os
import shutil
import struct
import subprocess
import sys

import numpy as np
import pytest

import wind_file as WF

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "scripts"))
CORPUS = os.path.join(HERE, "fixtures", "neutral")
EXP = json.load(open(os.path.join(CORPUS, "expected.json"), encoding="ascii"))
KNOWN = sorted(EXP["known"])
MALFORMED = sorted(EXP["malformed"])


def bits(x):
    """The binary64 of a value as an integer, so that -0.0 and 0.0 differ."""
    return struct.unpack("<q", struct.pack("<d", float(x)))[0]


def same(value, stated):
    """A returned value against a stated decimal string, bit for bit."""
    return bits(value) == bits(float(stated))


def same_list(values, stated):
    return len(values) == len(stated) and all(same(v, s) for v, s in zip(values, stated))


# ------------------------------------------------------------------ the strict reader

def _check_block(got, want):
    assert got["names"] == want["names"]
    assert len(got["tokens"]) == want["rows"]
    for name in want["names"]:
        assert same_list(got[name], want[name]), name


@pytest.mark.parametrize("name", KNOWN)
def test_every_known_value_file_returns_its_stated_values(name):
    e = EXP["known"][name]
    nf = WF.read_neutral(os.path.join(CORPUS, name), faces=e.get("faces_m"))
    assert nf.form == e["form"]
    assert set(nf.provenance) == set(e["provenance"])
    for k, v in e["provenance"].items():
        assert nf.provenance[k] == v if k == "when" else same(float(nf.provenance[k]), v)
    assert nf.gravity["law"] == e["gravity"]["law"]
    if e["gravity"]["law"] == "stated":
        assert same(nf.gravity["g0"], e["gravity"]["g0"])
        assert same(nf.gravity["reff"], e["gravity"]["reff"])
    for col in ("z", "gamma", "R"):
        assert same_list(nf.composition[col], e["composition"][col]), col
    for at in e.get("composition_at", []):
        g, r = WF.composition_at(nf, [float(at["z"])])
        assert same(g[0], at["gamma"]) and same(r[0], at["R"])
    if e["form"] == "column":
        assert nf.layout == e["layout"]
        if "static" in e:
            _check_block(nf.static, e["static"])
        else:
            assert nf.static is None
        if "records" in e:
            r, w = nf.records, e["records"]
            assert (r["names"], r["count"]) == (w["names"], w["count"])
            assert same_list(r["t"], w["t"])
            assert len(r["blocks"]) == len(w["blocks"])
            for got, want in zip(r["blocks"], w["blocks"]):
                _check_block(got, want)
        else:
            assert nf.records is None
        return
    b, w = nf.block_tokens, e["block"]
    assert (nf.hdr, nf.size) == (e["hdr"], e["size"])
    assert nf.lines == e["preamble_lines"]
    assert nf.block_lines == e["block_lines"]
    for k in ("Nxwind", "Nywind", "Nzwind", "Ntwind", "i_grid", "pressure", "when",
              "when_date", "when_ut_s"):
        assert b[k] == w[k], k
    assert (b["f107"] is None) == (w["f107"] is None)
    if w["f107"] is not None:
        assert same(b["f107"], w["f107"])
    assert same_list(b["time_h"], w["time_h"])
    assert nf.variables == e["variables"]
    assert nf.explicit_axes == e["explicit_axes"]
    for a in "xyz":
        if e["coords"][a] is None:
            assert nf.coords[a] is None, a
        else:
            assert same_list(nf.coords[a], e["coords"][a]), a
    if e["dt_wind_s"] is None:
        assert nf.dt_wind_s is None and nf.block_times_s is None
    else:
        assert same(nf.dt_wind_s, e["dt_wind_s"])
        assert same_list(nf.block_times_s, e["block_times_s"])
    nvals = 0
    for key, v in e["values"].items():
        n, var, i, j, k = key.split(",")
        got = nf.body[int(n) - 1, nf.variables.index(var), int(k) - 1, int(j) - 1,
                      int(i) - 1]
        assert same(got, v), key
        nvals += 1
    assert nvals == nf.body.size
    assert [(f["n"], f["var"], f["i"], f["j"], f["k"]) for f in e["fills"]] == nf.fills
    for f in e["fills"]:
        idx = (f["n"] - 1, nf.variables.index(f["var"]), 0, f["j"] - 1, f["i"] - 1)
        assert same(nf.stored[idx], f["stored"])


@pytest.mark.parametrize("name", MALFORMED)
def test_every_malformed_file_stops_with_its_rule_location_and_words(name):
    e = EXP["malformed"][name]
    with pytest.raises(WF.NeutralError) as x:
        WF.read_neutral(os.path.join(CORPUS, name),
                        faces=e.get("context", {}).get("faces_m"))
    msg = str(x.value)
    assert x.value.rule == e["rule"]
    assert x.value.location == e["location"]
    assert msg.startswith("ERROR: ") and "\n" not in msg
    for word in e["contains"]:
        assert word in msg, (word, msg)


def test_a_file_staged_as_background_neutral_names_that_file(tmp_path):
    p = tmp_path / "background.neutral"
    shutil.copyfile(os.path.join(CORPUS, "bad_comma.neutral"), p)
    with pytest.raises(WF.NeutralError) as x:
        WF.read_neutral(str(p))
    assert str(x.value).startswith("ERROR: %s: line 11: rule comma: " % p)


def test_the_mesh_rules_are_read_only_with_the_faces():
    for name in ("bad_coverage.neutral", "bad_top_face.neutral", "bad_faces.neutral"):
        nf = WF.read_neutral(os.path.join(CORPUS, name))
        assert nf.form == "column"


@pytest.mark.parametrize("tok, rule", [
    ("287.0", None), ("287.", None), (".5", None), ("-2E+3", None), ("+1.4015e+0", None),
    ("3", None), ("12,75", "comma"), ("1/2", "slash"), ("3*1.0", "asterisk"),
    ("2.955D+02", "d-exponent"), ("1.0d0", "d-exponent"), ("NaN", "finite"),
    ("-Infinity", "finite"), ("inf", "finite"), ("9.5e999", "finite"),
    ("3.5x", "number"), ("1.2.3", "number"), ("1.0+5", "number"), ("nand", "number"),
    ("1.0d", "number"), ("", "number"), ("e5", "number"), ("+", "number"),
    ("1.0e-310", "number"), ("1e-400", "number"), ("-4.9e-324", "number"),
    ("2.2250738585072013e-308", "number"), ("2.2250738585072014e-308", None),
    ("-2.2250738585072014e-308", None), ("0e-400", None), ("-0.0", None),
    ("2.2250738585072013830902327173324040642192159804623318306e-308", None),
    ("2.2250738585072013830902327173324040642192159804623318305e-308", "number"),
    ("-2.2250738585072013830902327173324040642192159804623318305e-308", "number"),
    ("22250738585072013830902327173324040642192159804623318306e-363", None),
    ("0.0000000001e+310", None), ("0.00001e-303", "number"),
    ("1e-1000027", "number"), ("1e-9999999999", "number"),
    ("1e-99999999999999999999999", "number"), ("1e99999999999999999999999", "finite"),
    ("1e1000000", "finite"), ("0e-99999999999999999999999", None),
    ("-0.0e99999999999", None), ("1.79769313486231580793728971405299e308", None),
    ("17976931348623158079372897140530341507993413271003782693618.0e250", "finite")])
def test_number_tokens_are_classed_as_the_specification_classes_them(tok, rule):
    """2**-1022 = 2.22507385850720138309...e-308: a nonzero decimal below it is a number
    stop, whatever binary64 it would round to; every digit and an exponent of any length
    decide it."""
    assert WF.number_rule(tok) == rule


def _column(*lines):
    """A column file of the base composition and static block with `lines` after line
    1 in place of its preamble."""
    return ("\n".join(("#neutral column",) + lines + (
        "#composition", "# z gamma R", " 0.0 1.4 287.0", "#static", "# z u v T",
        " 0.0 0 0 300.0", " 1000.0 0 0 300.0")) + "\n").encode("ascii")


def _stop(raw):
    with pytest.raises(WF.NeutralError) as x:
        WF.parse_neutral(raw, "f")
    return x.value.location, x.value.rule


@pytest.mark.parametrize("line, rule", [
    ("#gravity g0=0 reff=abc", "g0-reff"), ("#gravity g0=0 x", "g0-reff"),
    ("#gravity g0=NaN", "finite"), ("#gravity g0=", "number"), ("#gravity g0=1e-400",
                                                                 "number"),
    ("#gravity reff=1e22 g0=9.8", "gravity"), ("#gravity g0=9.8", "g0-reff"),
    ("#gravity g0=200 reff=x", "g0-range"), ("#gravity g0=9.8 x=1", "gravity"),
    ("#gravity g0=9.8 reff=1,5", "comma"), ("#gravity g0=9.8 reff=5", "reff-range"),
    ("#gravity g0=9.8 reff=1e22 x", "gravity"), ("#gravity", "tag-args"),
    ("#provenance f107", "provenance"), ("#provenance x=1", "provenance"),
    ("#provenance ap=1 ap=2", "provenance"), ("#provenance ap=1,5", "comma"),
    ("#provenance f107=", "number"), ("#provenance when=2023-13-01T00:00", "provenance"),
    ("#provenance when=2023-1-01T00:00", "provenance"), ("#parent 1 2 3", "tag")])
def test_a_tag_line_names_the_first_rule_it_breaks_in_the_stated_order(line, rule):
    assert _stop(_column(line)) == ("line 2", rule)


def test_when_is_a_record_checked_by_its_field_ranges_only():
    nf = WF.parse_neutral(_column("#provenance when=2023-02-30T23:59 lat=-44"))
    assert nf.provenance["when"] == "2023-02-30T23:59"


def test_a_row_classes_and_checks_its_tokens_from_the_left():
    raw = _column().replace(b" 1000.0 0 0 300.0", b" -5.0 0 0 NaN")
    assert _stop(raw) == ("line 8", "increasing")
    raw = _column().replace(b" 1000.0 0 0 300.0", b" 1000.0 0 1,0 0.5")
    assert _stop(raw) == ("line 8", "comma")
    raw = _column().replace(b" 0.0 1.4 287.0", b" 0.0 1.0 x")
    assert _stop(raw) == ("line 4", "gamma")


def test_the_byte_rules_name_the_first_byte_of_the_first_512():
    raw = _column().replace(b" 1000.0 0 0 300.0", b" 1000.0\t0 0\r300.0")
    assert _stop(raw) == ("line 8", "tab")
    raw = _column().replace(b" 1000.0 0 0 300.0", b" 1000.0\x01 0\t0 300.0")
    assert _stop(raw) == ("line 8", "byte")
    raw = _column().replace(b" 1000.0 0 0 300.0", b" 1000.0 0 0 300.0" + b" " * 500 + b"\r")
    assert _stop(raw) == ("line 8", "length")


def test_a_text_that_ends_at_a_block_tag_names_its_names_line_at_the_tag():
    raw = b"#neutral column\n#composition\n# z gamma R\n 0.0 1.4 287.0\n#static\n"
    assert _stop(raw) == ("line 5", "names")


def test_a_column_without_composition_stops_at_its_last_line_before_count():
    raw = b"#neutral column\n#records 3\n# z T u v\n#t 0\n 0 300 0 0\n 1 300 0 0\n"
    assert _stop(raw) == ("line 2", "composition")
    raw = (b"#neutral column\n#provenance ap=1\n")
    assert _stop(raw) == ("line 2", "composition")


def _block(lines):
    b = ("\n".join(lines) + "\n").encode("ascii")
    return (b + b" " * (240 - len(b))).decode("ascii").lower()


@pytest.mark.parametrize("text, date, ut", [
    ("when=2025-06-25T17:30", 20250625, 63000), ("when=0000-00-00T00:00", 0, 0),
    ("when=2025-06-25T+1:-5", 20250625, 3300), ("when=20 5- 6-25T 1: 2", 2050625, 3720),
    ("when=    -  -  T  :  ", 0, 0), ("when=2025-06-2xT00:00", None, None),
    ("when=2025", None, None), ("when=+   -06-25T17:30", None, None),
    ("when=2025-06-25T17: -", None, None)])
def test_the_block_when_is_held_as_date_and_ut_seconds(text, date, ut):
    _t, d, s = WF._block_when(_block(["# a", "# " + text, "# c"]))
    assert (d, s) == (date, ut)


def test_a_block_when_whose_last_field_passes_byte_240_does_not_read():
    lower = ("# a\n# b\n#" + " " * 211 + "when=2025-06-25t00:00\n")[:240]
    assert lower.find("when=") == 220 and WF._block_when(lower) == (None, None, None)


@pytest.mark.parametrize("text, value", [
    ("f107=116.9 x", 116.9), ("f107=1.5D2,", 150.0), ("f107=.5/", 0.5), ("f107=7.", 7.0),
    ("f107= 116.9", None), ("f107=2*58.", None), ("f107=-3", None), ("f107=0", None),
    ("f107=1e-400", None), ("f107=1e400", None), ("f107=nan", None), ("f107=1.0d", None),
    ("f107=+116.9", 116.9), ("f107=-0", None), ("f107=1e-99999999999999999999999", None),
    ("f107=1d99999999999999999999999", None), ("f107=0e-99999999999999999999999", None),
    ("f107=2.2250738585072013830902327173324040642192159804623318306d-308",
     2.2250738585072014e-308),
    ("f107=2.2250738585072013830902327173324040642192159804623318305e-308", None)])
def test_the_block_f107_is_one_number_token(text, value):
    assert WF._block_f107(_block(["# a", "# " + text, "# c"])) == value


@pytest.mark.parametrize("old, new, rule", [
    ("Nxwind=2 ", "Nxwind=0002 ", None), ("Nxwind=2 ", "Nxwind=2. ", "dims"),
    ("Nxwind=2 ", "Nxwind=-2 ", "dims"), ("Ntwind=2 ", "Ntwind=2.000 ", "dims")])
def test_a_block_count_is_a_run_of_digits_only(old, new, rule):
    raw = open(os.path.join(CORPUS, "base_lattice.neutral"), "rb").read()
    hdr = int(raw[21:29])
    blk = raw[hdr - 240:hdr].rstrip(b" ").replace(old.encode(), new.encode(), 1)
    assert blk != raw[hdr - 240:hdr].rstrip(b" ")
    raw = raw[:hdr - 240] + blk + b" " * (240 - len(blk)) + raw[hdr:]
    if rule is None:
        assert WF.parse_neutral(raw, "f").block_tokens["Nxwind"] == 2
    else:
        assert _stop(raw) == ("line 7", rule)


def test_two_equal_rows_return_the_values_the_specification_states_between_them():
    """The specification's example: 1.4 and 287.0 return 1.4000000000000001 and
    287.00000000000006 at a height between the nodes, the rows themselves at the
    nodes."""
    raw = (b"#neutral column\n#composition\n# z gamma R\n -2000.0 1.4 287.0\n"
           b" 98000.0 1.4 287.0\n#static\n# z u v T\n 0.0 0 0 300.0\n 1000.0 0 0 300.0\n")
    g, r = WF.composition_at(WF.parse_neutral(raw), [-2000.0, 0.0, 98000.0])
    assert [bits(x) for x in g] == [bits(1.4), bits(1.4000000000000001), bits(1.4)]
    assert [bits(x) for x in r] == [bits(287.0), bits(287.00000000000006), bits(287.0)]


def test_a_two_row_table_is_the_straight_line_and_extends_beyond_its_ends():
    raw = (b"#neutral column\n#composition\n# z gamma R\n 0.0 1.4 280.0\n"
           b" 1000.0 1.3 300.0\n#static\n# z u v T\n 0.0 0 0 300.0\n 1000.0 0 0 300.0\n")
    nf = WF.parse_neutral(raw)
    g, r = WF.composition_at(nf, [0.0, 500.0, 1000.0, 2000.0, -1000.0])
    assert np.allclose(r, [280.0, 290.0, 300.0, 320.0, 260.0], rtol=0, atol=1e-9)
    assert np.allclose(g, [1.4, 1.35, 1.3, 1.2, 1.5], rtol=0, atol=1e-12)


# ------------------------------------------------------------------------ the writers

def _tokens(block):
    return block["names"], block["tokens"]


@pytest.mark.parametrize("name", [n for n in KNOWN if EXP["known"][n]["form"] == "column"])
def test_a_column_written_from_its_tokens_is_the_corpus_file(name):
    """The corpus's column files are in the writers' canonical text (one blank before
    each token); written again from the tokens the reader returns, each is the same
    bytes."""
    raw = open(os.path.join(CORPUS, name), "rb").read()
    nf = WF.parse_neutral(raw, name)
    g = nf.gravity
    gravity = (None if g["law"] == "default" else {"g0": 0} if g["law"] == "zero" else
               {"g0": g["tokens"][0], "reff": g["tokens"][1]})
    records = None
    if nf.records is not None:
        records = (nf.records["names"],
                   [(t, b["tokens"]) for t, b in zip(nf.records["t_tokens"],
                                                     nf.records["blocks"])])
        # the writer states the count it writes; a count with leading zeros is read
        # and written as its canonical decimal
        line = nf.lines[nf.records["line"] - 1].encode("ascii")
        raw = raw.replace(line + b"\n", b"#records %d\n" % nf.records["count"], 1)
    out = WF.column_text(nf.composition["tokens"],
                         static=None if nf.static is None else _tokens(nf.static),
                         records=records, provenance=nf.provenance, gravity=gravity)
    assert out == raw


def test_a_column_written_from_values_reads_back_bit_for_bit(tmp_path):
    third = 1.0 / 3.0
    comp = [(-1500.0, 1.4 + 1e-15, 287.05287), (0.1, 1.4, 287.0 + third),
            (123456.789, 1.6666666666666667, 2.3362e3)]
    static = [(-2000.0, -0.0, 2.2250738585072014e-308, 290.0), (10.0 * third, 1e300, -1e-300, 255.5 + third),
              (130000.0, 17.958524936585686, 0.30000000000000004, 1182.09)]
    records = [(0.0, [(-2000.0, 300.0), (140000.0, 1000.0 / 3.0)]),
               (600.0 + third, [(-2000.0, 299.9), (65000.5, 250.25), (140000.0, 99999.0)])]
    p = tmp_path / "background.neutral"
    WF.write_column(str(p), comp, static=(("z", "u", "v"), [r[:3] for r in static]),
                    records=(("z", "T"), records),
                    provenance={"when": "2025-06-25T17:00", "f107": 116.9, "ap": 27},
                    gravity={"g0": 9.80665, "reff": 6371008.8})
    nf = WF.read_neutral(str(p))
    assert nf.layout == "static u v, T records" and nf.gravity["law"] == "stated"
    for c, col in enumerate(("z", "gamma", "R")):
        assert [bits(x) for x in nf.composition[col]] == [bits(r[c]) for r in comp]
    for c, col in enumerate(("z", "u", "v")):
        assert [bits(x) for x in nf.static[col]] == [bits(r[c]) for r in static]
    assert [bits(t) for t in nf.records["t"]] == [bits(t) for t, _r in records]
    for b, (_t, rows) in zip(nf.records["blocks"], records):
        assert [bits(x) for x in b["T"]] == [bits(r[1]) for r in rows]
    assert bits(nf.gravity["reff"]) == bits(6371008.8)
    assert open(str(p)).read().splitlines()[1:3] == [
        "#provenance when=2025-06-25T17:00 f107=116.9 ap=27.0",
        "#gravity g0=9.80665 reff=6371008.8"]


def test_the_writers_refuse_what_the_reader_would_stop():
    comp = [(0.0, 1.4, 287.0)]
    rows = [(0.0, 0.0, 0.0, 300.0), (1000.0, 0.0, 0.0, 300.0)]
    with pytest.raises(ValueError, match="not finite"):
        WF.column_text([(0.0, 1.4, float("nan"))], static=(("z", "u", "v", "T"), rows))
    with pytest.raises(ValueError, match="rule d-exponent"):
        WF.column_text([(0.0, "1.4D0", 287.0)], static=(("z", "u", "v", "T"), rows))
    with pytest.raises(ValueError, match="subnormal"):
        WF.column_text(comp, static=(("z", "u", "v", "T"), [(0.0, 5e-324, 0.0, 300.0),
                                                           (1.0, 0.0, 0.0, 300.0)]))
    with pytest.raises(WF.NeutralError, match="rule temperature"):
        WF.column_text(comp, static=(("z", "u", "v", "T"), [(0.0, 0.0, 0.0, 0.5),
                                                           (1.0, 0.0, 0.0, 300.0)]))
    with pytest.raises(WF.NeutralError, match="rule layout"):
        WF.column_text(comp, static=(("z", "u", "v"), [r[:3] for r in rows]))
    assert WF.column_text(comp, static=(("z", "u", "v", "T"), rows),
                          gravity={"g0": 0.0}).splitlines()[1] == b"#gravity g0=0"


# the arguments of the corpus's lattices, stated by hand from their block lines and notes
LATTICES = {
    "base_lattice.neutral": dict(
        case="BASE", i_grid=-1, time_h=(0.0, 1.0), dims=(2, 1, 3, 2),
        ranges=((170.25, 170.75), (-43.6, -43.6), None), when="2025-06-25T00:00",
        f107=116.9, provenance={"when": "2025-06-25T17:00", "f107": "116.9"},
        gravity=None, comp=[("0.0", "1.4015", "287.11")],
        axes={"z": [0.0, 5000.0, 15000.0]}, fills={}),
    "kv_lattice_static_axes.neutral": dict(
        case="KV-AXES", i_grid=-1, time_h=(0.0, 0.0), dims=(4, 3, 5, 1),
        ranges=(None, None, None), when="2023-11-05T12:00", f107=88.4,
        provenance={"when": "2023-11-05T09:15", "f107": "90.2", "f107a": "95.0",
                    "ap": "7", "lat": "-44.0", "lon": "170.0"},
        gravity=None, comp=[("0.0", "1.4", "287.0")],
        axes={"x": [165 + 1.25 * i + 0.25 * i * i for i in range(1, 5)],
              "y": [-47 + 0.5 * j + 0.75 * j * j for j in range(1, 4)],
              "z": [-500 + 4000 * k + 1500 * k * k for k in range(5)]}, fills={}),
    "kv_lattice_static_p.neutral": dict(
        case="KV-STATIC-P", i_grid=1, time_h=(0.0, 0.0), dims=(3, 2, 4, 1),
        ranges=((0.0, 20.0), (-5.0, 7.5), (0.0, 90.0)), when=None, f107=None,
        provenance=None, gravity={"g0": "9.81", "reff": "1e+22"},
        comp=[("-1000.0", "1.4", "287.0"), ("95000.0", "1.39", "289.5")], axes={},
        fills={(1, "U", 2, 1, 1): -999.0}),
    "kv_lattice_time_p_axes.neutral": dict(
        case="KV-CLOCK-P", i_grid=-1, time_h=(0.0, 6.0), dims=(2, 3, 6, 3),
        ranges=((179.5, -179.5), (-44.5, -43.0), None), when="2025-06-25T00:00",
        f107=None, provenance=None, gravity=None,
        comp=[("-500.0", "1.4015", "287.11"), ("30000.0", "1.4", "287.5"),
              ("200000.0", "1.37", "301.25")],
        axes={"z": [2500 * k + 250 * k * k for k in range(6)]},
        fills={(2, "T", 1, 3, 1): -300.5}),
    "kv_lattice_time_range.neutral": dict(
        case="KV-CLOCK", i_grid=2, time_h=(1.5, 2.0), dims=(5, 1, 3, 2),
        ranges=((-10.0, 30.0), (4.0, 4.0), (0.0, 60.0)), when=None, f107=95.5,
        provenance=None, gravity={"g0": 0}, comp=[("0.0", "1.4", "287.0")], axes={},
        fills={}),
}

#: the corpus's closed forms of the frames (expected.json "closed_form"), 1-based
CLOSED = {"U": lambda n, i, j, k: 100 * n + 10 * i + j + 0.125 * k,
          "V": lambda n, i, j, k: -(50 * n + 7 * i + 3 * j + 0.25 * k),
          "T": lambda n, i, j, k: 200 + 30 * n + 4 * i + 1.5 * j + 9 * k,
          "p": lambda n, i, j, k: 100000.0 / 2 ** (k - 1) + 1000 * n + 100 * i + 10 * j}


def _frames(a):
    nx, ny, nz, nt = a["dims"]
    names = ["U", "V", "T", "p"]
    out = np.empty((nt, len(names), nz, ny, nx))
    for n in range(1, nt + 1):
        for v, name in enumerate(names):
            for k in range(1, nz + 1):
                for j in range(1, ny + 1):
                    for i in range(1, nx + 1):
                        out[n - 1, v, k - 1, j - 1, i - 1] = a["fills"].get(
                            (n, name, i, j, k), CLOSED[name](n, i, j, k))
    return out


@pytest.mark.parametrize("name", sorted(LATTICES))
def test_the_lattice_header_writer_gives_the_bytes_of_the_corpus_file(name):
    a = LATTICES[name]
    raw = open(os.path.join(CORPUS, name), "rb").read()
    hdr = int(raw[21:29])
    block = WF.lattice_block(a["case"], a["i_grid"], a["time_h"], a["dims"], a["ranges"],
                             when=a["when"], f107=a["f107"])
    assert block == raw[hdr - 240:hdr]
    head = WF.lattice_text(block, a["comp"], provenance=a["provenance"],
                           gravity=a["gravity"])
    assert head == raw[:hdr]


@pytest.mark.parametrize("name", sorted(LATTICES))
def test_a_lattice_written_from_its_closed_forms_is_the_corpus_file(tmp_path, name):
    a = LATTICES[name]
    block = WF.lattice_block(a["case"], a["i_grid"], a["time_h"], a["dims"], a["ranges"],
                             when=a["when"], f107=a["f107"])
    head = WF.lattice_text(block, a["comp"], provenance=a["provenance"],
                           gravity=a["gravity"])
    p = tmp_path / "background.neutral"
    frames = _frames(a)
    nf = WF.write_lattice(str(p), head, [a["axes"][x] for x in "xyz" if x in a["axes"]],
                          frames)
    assert p.read_bytes() == open(os.path.join(CORPUS, name), "rb").read()
    assert np.array_equal(np.asarray(nf.stored), frames.astype("<f4"))


def test_the_block_writer_refuses_a_case_name_with_a_token_and_a_range_beyond_f72():
    args = dict(i_grid=1, time_h=(0.0, 0.0), dims=(2, 1, 2, 1))
    with pytest.raises(ValueError, match="block token"):
        WF.lattice_block("TimeBox", ranges=((0, 1), (0, 0), (0, 1)), **args)
    for bad in (10000.0, -1000.0, 9999.996):
        with pytest.raises(ValueError, match="f7.2"):
            WF.lattice_block("BOX", ranges=((0.0, bad), (0, 0), (0, 1)), **args)
    b = WF.lattice_block("BOX", ranges=((-999.99, 9999.99), (0, 0), (0, 1)), **args)
    assert b.split(b"\n")[2].startswith(b"# x_range[-999.99:9999.99] ")
    long_name = WF.lattice_block("ABCDEFGHIJKLMNOPQRS", ranges=((0, 1), (0, 0), (0, 1)),
                                 **args)
    assert long_name.startswith(b"# Case = ABCDEFGHIJKLMNOPi_grid = 1   i_pressure = 1   ")
    # get_wind_header.f get_wind_header() tests the 16 characters it writes, and states
    # f107 only when it is positive
    cut = WF.lattice_block("ABCDEFGHIJKLMNOPtime", ranges=((0, 1), (0, 0), (0, 1)), **args)
    assert cut.startswith(b"# Case = ABCDEFGHIJKLMNOPi_grid")
    for f107, line in ((0.0, b"# Nxwind = 2"), (-1.0, b"# Nxwind = 2"),
                       (120.0, b"# Nxwind=2 Nywind=1 Nzwind=2 Ntwind=1  f107=120.0")):
        blk = WF.lattice_block("BOX", ranges=((0, 1), (0, 0), (0, 1)), f107=f107, **args)
        assert blk.split(b"\n")[1].startswith(line), (f107, blk)


def test_the_lattice_reader_reads_a_neutral_lattice_as_a_windfile():
    w = WF.read_lattice(os.path.join(CORPUS, "kv_lattice_time_p_axes.neutral"))
    assert w.header["hdr"] == 358 and w.names == ["U", "V", "T", "P"]
    assert w.body.shape == (3, 4, 6, 3, 2) and w.t_h.tolist() == [0.0, 3.0, 6.0]
    assert w.z_m.tolist() == [0.0, 2750.0, 6000.0, 9750.0, 14000.0, 18750.0]
    assert float(w.body[1, 2, 0, 2, 0]) == -300.5          # stored, not filled
    h = WF.solver_header(w)
    assert (h["n_wind_grid"], h["dt_wind"]) == (6, 10800.0)
    col = WF.column(w, 0, 2)
    assert col["T"][1, 0] == CLOSED["T"](2, 1, 3, 2)          # the level-1 fill
    with pytest.raises(ValueError, match="column file, not a lattice"):
        WF.read_lattice(os.path.join(CORPUS, "base_column.neutral"))


def test_the_check_command_prints_ok_or_the_stop():
    def run(*a):
        return subprocess.run([sys.executable, "-I", os.path.join(SCRIPTS, "wind_file.py"),
                               "check"] + list(a), capture_output=True, text=True)
    ok = run(os.path.join(CORPUS, "kv_column_static.neutral"))
    assert ok.returncode == 0 and ok.stdout.startswith("OK: ") and "static u v T" in ok.stdout
    bad = run(os.path.join(CORPUS, "bad_top_face.neutral"), "--faces", "-1000", "120000")
    assert bad.returncode == 1 and "line 12: rule top-face" in bad.stdout
    lat = run(os.path.join(CORPUS, "kv_lattice_static_axes.neutral"))
    assert lat.returncode == 0 and "block when date 20231105 UT 43200 s" in lat.stdout


# ------------------------------------------------------------------- the probe

BODY_RULES = ("size", "byte-order", "finite", "temperature", "pressure", "increasing")
VALUE_RULES = ("tokens", "number", "comma", "slash", "asterisk", "d-exponent", "finite",
               "temperature", "increasing", "gamma", "gas-constant")


def _composition_end(path):
    """The last line of the #composition rows of a file."""
    text = open(path, "rb").read().decode("ascii", "replace").split("\n")
    inside = False
    for n, line in enumerate(text, 1):
        if line.startswith("#composition"):
            inside = True
        elif inside and line.startswith("#") and not line.startswith("# "):
            return n - 1
    return len(text)


@pytest.mark.parametrize("name", KNOWN)
def test_the_probe_returns_the_form_law_layout_and_clock_of_each_known_file(name):
    e = EXP["known"][name]
    pr = WF.probe_neutral(os.path.join(CORPUS, name))
    assert pr["form"] == e["form"]
    assert pr["gravity"]["law"] == e["gravity"]["law"]
    if e["gravity"]["law"] == "stated":
        assert same(pr["gravity"]["g0"], e["gravity"]["g0"])
        assert same(pr["gravity"]["reff"], e["gravity"]["reff"])
    assert set(pr["provenance"]) == set(e["provenance"])
    for col in ("z", "gamma", "R"):
        assert same_list(pr["composition"][col], e["composition"][col]), col
    if e["form"] == "column":
        r = e.get("records")
        assert pr["layout"] == e["layout"]
        assert pr["records"] == (r["count"] if r else 0)
        assert pr["records_uv"] == bool(r and "u" in r["names"])
        assert same_list(pr["record_times_s"], r["t"] if r else [])
        assert pr["static_rows"] == (e["static"]["rows"] if "static" in e else 0)
        return
    b, w = pr["block_tokens"], e["block"]
    assert pr["hdr"] == e["hdr"] and pr["block_lines"] == e["block_lines"]
    for k in ("Nxwind", "Nywind", "Nzwind", "Ntwind", "i_grid", "pressure", "when"):
        assert b[k] == w[k], k
    assert pr["static"] == (w["Ntwind"] == 1)
    assert pr["variables"] == e["variables"]


@pytest.mark.parametrize("name", sorted(
    n for n, e in EXP["malformed"].items()
    if n.startswith("bad_lattice_") and e["rule"] in BODY_RULES))
def test_the_probe_never_reads_a_lattice_body(name):
    assert WF.probe_neutral(os.path.join(CORPUS, name))["form"] == "lattice"


@pytest.mark.parametrize("name", sorted(
    n for n, e in EXP["malformed"].items()
    if e["rule"] not in BODY_RULES + ("coverage", "top-face", "faces")))
def test_within_its_reach_the_probe_names_the_rule_and_location_of_the_reader(name):
    e = EXP["malformed"][name]
    path = os.path.join(CORPUS, name)
    if e["rule"] in VALUE_RULES and int(e["location"].split()[1]) > _composition_end(path):
        assert WF.probe_neutral(path)["form"] == "column"   # counted, not read
        return
    with pytest.raises(WF.NeutralError) as x:
        WF.probe_neutral(path)
    assert (x.value.rule, x.value.location) == (e["rule"], e["location"])


def test_the_probe_of_an_absent_file_is_none(tmp_path):
    assert WF.probe_neutral(str(tmp_path / "background.neutral")) is None


# --------------------------------------------------------------- column.out

def test_column_out_reads_the_record_the_solver_writes(tmp_path):
    """column.out as set_bak_prof.f writes it: the names line, then one record of
    eleven es25.16e3 numbers per ladder row (written here in that form)."""
    rows = [[-250.0 + 500.0 * k, 1.2 - 0.01 * k, 1.0e5 * 0.9 ** k, 288.0 - 3.25 * k,
             290.0 + k / 3.0, 1.0e-4 * (k + 1), 9.81, 287.0, 1.4, 2.5 * k, -1.0 / 7.0]
            for k in range(4)]

    def es(x):
        m, e = ("%.16E" % x).split("E")
        return ("%sE%+04d" % (m, int(e))).rjust(25)
    p = tmp_path / "column.out"
    p.write_text(WF.COLUMN_OUT_HEAD + "\n" +
                 "".join("".join(es(x) for x in r) + "\n" for r in rows))
    col = WF.read_column_out(str(p))
    assert list(col) == list(WF.COLUMN_OUT)
    for i, name in enumerate(WF.COLUMN_OUT):
        assert [bits(x) for x in col[name]] == [bits(r[i]) for r in rows], name
    p.write_text("#  z  rho  p  T\n")
    with pytest.raises(ValueError, match="names line"):
        WF.read_column_out(str(p))
    p.write_text(WF.COLUMN_OUT_HEAD + "\n 1.0 2.0\n")
    with pytest.raises(ValueError, match="line 2 holds 2 numbers, not 11"):
        WF.read_column_out(str(p))


# ----------------------------------------------------- the block's tokens

# the trimmed lines of get_wind_header.f (line 2 ends at its last token)
L1 = "# Case = PLANT   i_grid = -1  i_pressure = 1   Time[   0.00:   1.00]  |"
L2 = "# Nxwind=1 Nywind=1 Nzwind=3 Ntwind=2 when=2025-05-28T00:00 f107=144.3"
L3 = "# x_range[ 170.10: 170.10] y_range[ -43.60: -43.60] z_range[   0.00:   2.00]  |"


def header(lines):
    h = ("\n".join(lines) + "\n").encode("latin-1")
    assert len(h) <= 240
    return h + b" " * (240 - len(h))


def test_tokens_read_as_the_solver_reads_them():
    lower = header((L1, L2, L3)).decode("latin-1").lower()
    assert WF.get_value(lower, "nzwind") == 3.0 and WF.get_value(lower, "ntwind") == 2.0
    assert WF.get_value(lower, "time", two=True) == (0.0, 1.0)
    assert WF.get_value(lower, "y_range", two=True) == (-43.6, -43.6)
    assert WF.get_value(lower, "composition") is None
    bad = header((L1, L2 + " composition=2", L3))
    with pytest.raises(ValueError, match="composition = 2, which must be 0 or 1"):
        WF.parse_header(bad)
    h = WF.parse_header(header((L1, L2, L3)))
    assert (h["when"], h["f107"], h["case"], h["i_grid"], h["i_pressure"]) == (
        "2025-05-28T00:00", 144.3, "PLANT", -1, 1)
    assert (h["Nx"], h["Ny"], h["Nz"], h["Nt"], h["composition"]) == (1, 1, 3, 2, 0)
    assert h["t_h"] == (0.0, 1.0) and h["z_range"] == (0.0, 2.0)
    assert h["lines"] == [L1, L2, L3]
    # the explicit-axis count of one axis (wind_header.f's rule)
    assert WF.n_coord(3, None, None) == 3 and WF.n_coord(3, 0.0, 2.0) == 0
    assert WF.n_coord(1, None, None) == 0 and WF.n_coord(3, 2.0, 2.0) == 3


def test_a_date_line_x_range_is_unwrapped_before_the_axis_test():
    """On a latitude-longitude frame (i_grid < 0) an x range across the date line,
    [170, -170], is unwrapped to [170, 190] before wind_header.f's explicit-axis test, so
    it counts no explicit x value (solver_header's n_wind_grid); on a Cartesian frame, or
    with one x node, the range is read as written."""
    H = {"x_range": (170.0, -170.0), "i_grid": -1, "Nx": 5}
    assert WF._x_range(H) == (170.0, 190.0)
    assert WF.n_coord(H["Nx"], *WF._x_range(H)) == 0
    assert WF.n_coord(H["Nx"], *H["x_range"]) == 5
    assert WF._x_range(dict(H, i_grid=1)) == (170.0, -170.0)
    assert WF._x_range(dict(H, Nx=1)) == (170.0, -170.0)
    assert WF._x_range(dict(H, x_range=(-170.0, 170.0))) == (-170.0, 170.0)
    wf = WF.WindFile(dict(H, Ny=1, Nz=3, Nt=1, y_range=(-43.6, -43.6), z_range=(0.0, 2.0),
                          t_h=(0.0, 0.0)),
                     np.array([0.0, 1000.0, 2000.0]), np.array([0.0]), [], None, {})
    assert WF.solver_header(wf)["n_wind_grid"] == 0
    assert WF.solver_header(WF.WindFile(dict(wf.header, i_grid=1), wf.z_m, wf.t_h, [], None,
                                        {}))["n_wind_grid"] == 5


def test_files_of_idealized_background_read_their_layout(tmp_path):
    """The idealized lattice: its preamble states one composition row (gamma
    1.4, R = R*/M of the analytic pressure) and the law its pressure is
    integrated with; its block is get_wind_header()'s; a range the f7.2 field
    cannot hold is written as an explicit axis in metres."""
    import idealized_background as IB
    q = str(tmp_path / "ideal.neutral")
    IB.build_idealized(outpath=q, z1=20.0, dz=1.0, t0=0.0, t1=2.0, dt=1.0,
                       when="2025-05-28T00:00", f107=144.3)
    nf = WF.read_neutral(q)
    assert nf.form == "lattice" and nf.variables == ["U", "V", "T", "p"]
    assert nf.composition["tokens"] == [["0.0", "1.4", repr(8.31447 / 0.0289644)]]
    assert nf.gravity["tokens"] == ("9.80665", "1.0E+22")
    assert nf.block_lines[1] == ("# Nxwind=1 Nywind=1 Nzwind=21 Ntwind=3 "
                                 "when=2025-05-28T00:00 f107=144.3")
    assert nf.coords["z"].tolist() == [1000.0 * k for k in range(21)]
    assert nf.body.shape == (3, 4, 21, 1, 1) and nf.explicit_axes == []
    c = str(tmp_path / "xy.neutral")
    IB.build_idealized(outpath=c, z1=30.0, dz=1.5, t0=0.0, t1=3.0, dt=1.0, Nx=2,
                       Ny=3, i_grid=1, x_range=(-2000.0, 2000.0), y_range=(0.0, 50.0),
                       g_model="inverse-square", r_earth=6.4e6)
    nf = WF.read_neutral(c)
    assert nf.explicit_axes == ["x"] and nf.coords["x"].tolist() == [-2.0e6, 2.0e6]
    assert nf.block_tokens["y_range"] == (0.0, 50.0)
    assert nf.gravity["g0"] == 3.986019e14 / 6.4e6 ** 2 and nf.gravity["reff"] == 6.4e6
    assert nf.body.shape == (4, 4, 21, 3, 2)
    # the inverse-square law implies the hydrostatic re-integration under that law
    h = str(tmp_path / "xyh.neutral")
    IB.build_idealized(outpath=h, z1=30.0, dz=1.5, t0=0.0, t1=3.0, dt=1.0, Nx=2,
                       Ny=3, i_grid=1, x_range=(-2000.0, 2000.0), y_range=(0.0, 50.0),
                       g_model="inverse-square", r_earth=6.4e6, hydrostatic_p=True)
    with open(c, "rb") as f1, open(h, "rb") as f2:
        assert f1.read() == f2.read()


def test_importing_the_reader_loads_no_plotting_library():
    code = ("import sys; sys.path.insert(0, %r); import wind_file; "
            "print('matplotlib' in sys.modules)" % SCRIPTS)
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True)
    assert out.returncode == 0 and out.stdout.strip() == "False", out.stderr


def plant_lattice(tmp_path, name="background.neutral"):
    """A lattice background.neutral of one column, three levels (0, 1, 2 km) and two
    frames, written by the writer of the stage; U, V, T and p of frame t, variable v,
    level k hold 1000 t + 100 v + k + 1."""
    block = WF.lattice_block("PLANT", 1, (0.0, 1.0), (1, 1, 3, 2),
                             ((0.0, 0.0), (0.0, 0.0), (0.0, 2.0)))
    frames = np.array([[[[[1000 * t + 100 * v + k + 1]] for k in range(3)]
                        for v in range(4)] for t in range(2)], dtype="<f4")
    p = tmp_path / name
    WF.write_lattice(str(p), WF.lattice_text(block, [(0.0, 1.4, 287.0)]), [], frames)
    return str(p)


def test_the_stage_readers_read_a_lattice_and_refuse_every_other_file(tmp_path, capsys):
    pytest.importorskip("matplotlib")
    import build_background as BB
    import plot_wind as PW
    p = plant_lattice(tmp_path)
    H, b, z_km = BB.read_wind_file(p)
    assert z_km.tolist() == [0.0, 1.0, 2.0] and H["Nz"] == 3 and b.shape == (2, 4, 3, 1, 1)
    PW.main([p, "--navg", "0", "--out", str(tmp_path / "check.png")])
    out = capsys.readouterr().out
    assert "(dims 1x1x3, nvar=4, Nt=2)" in out and "U: 1.00 .. 1003.00" in out
    assert "P: 301.00 .. 1303.00" in out
    # a file the reader stops is refused with its located message
    short = tmp_path / "short.neutral"
    short.write_bytes(open(p, "rb").read()[:-4])
    with pytest.raises(SystemExit, match="short.neutral"):
        PW.main([str(short), "--out", str(tmp_path / "x.png")])
    # a file of another form and a column file are not lattices of background.neutral
    other = tmp_path / "other.lattice"
    other.write_bytes(header((L1, L2, L3)) + bytes(96))
    for f, why in ((str(other), "not a lattice background.neutral"),
                   (os.path.join(CORPUS, "base_column.neutral"), "column file, not a lattice")):
        with pytest.raises(ValueError, match=why):
            BB.read_wind_file(f)
        with pytest.raises(SystemExit, match=why):
            PW.main([f, "--out", str(tmp_path / "y.png")])
