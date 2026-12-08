"""The Fortran reader of background.neutral against the corpus.

Recurring task: every change of src/neutral/background/neutral_file.f (module
neutral_file), of the dump mode of src/tools/probe_wind.f or of the corpus under
tests/fixtures/neutral/ is held here.  The built `probe_wind -dump <file> -all`
prints every value nf_read() holds, each real to 17 significant digits; the test
compares each printed value with expected.json, whose values are closed forms of the
indices written by build_corpus.py (no reader of the repository), and whose
composition between table nodes is build_corpus.py's own transcription of
spline_subs.f spline() and splint(), never with the output of another reader.  Every
malformed file must end the program with status 1 and one ERROR line (the compiler's
own STOP line aside) holding the words expected.json states for it (the path given,
the location and `rule <id>`), the location in its one text (`: <location>: rule
<id>:`).  `probe_wind -dump <file> -probe` prints what nf_probe() returns; on every
valid file it must agree with expected.json, and on a lattice whose only fault lies
in its size or body it must read without a stop (nf_probe() never reads the body).

This file builds nothing: it SKIPs when no probe_wind binary is present; locate it
with WARMX_SRC=<tree>/src or build it in the repository tree (cd src; make
probe_wind after the site's module load).

Suites run through skill/stages/develop/scripts/checks.sh suites assimilation
on a compute node; on a login node one file at a time, from the stage directory:
    $WARMX_PYTHON -I -m pytest -q -p no:cacheprovider tests/<file>
($WARMX_PYTHON: the stage's interpreter, named by the site profile).
"""
import json
import os
import re
import subprocess

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", "..", "..", ".."))
SRC = os.environ.get("WARMX_SRC") or os.path.join(REPO, "src")
PROBE = os.path.join(SRC, "probe_wind")
CORPUS = os.path.join(HERE, "fixtures", "neutral")
EXPECTED = json.load(open(os.path.join(CORPUS, "expected.json"), encoding="ascii"))

needs_probe = pytest.mark.skipif(
    not os.access(PROBE, os.X_OK),
    reason=f"probe_wind binary absent at {PROBE} (set WARMX_SRC)")

LAYOUT = {"static u v T": "1", "static u v, T records": "2",
          "T, u and v records": "3"}


def run(args):
    p = subprocess.run([PROBE] + args, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT)
    return p.returncode, p.stdout.decode("ascii", "replace")


def f(s):
    """The binary64 a printed or expected decimal names."""
    return float(s)


def parse(out):
    """The dump: a list of (first word, rest of the line) and lookup tables."""
    d = {"lines": [], "comp": [], "gas": [], "static": [], "record": [],
         "recrow": [], "coord": {}, "value": {}, "fill": [], "btime": [],
         "preamble": [], "blockline": [], "prov": {}, "provv": {},
         "explicit": {}}
    for line in out.splitlines():
        w = line.split(" ")
        k = w[0]
        if k == "composition" and w[1] != "rows":
            d["comp"].append([f(x) for x in w[2:5]])
        elif k == "gas":
            d["gas"].append([f(x) for x in w[1:4]])
        elif k == "static" and w[1] not in ("rows", "T"):
            d["static"].append([f(x) for x in w[2:]])
        elif k == "record":
            d["record"].append((f(w[2]), int(w[3])))
        elif k == "recrow":
            d["recrow"].append((int(w[1]), [f(x) for x in w[3:]]))
        elif k == "coord":
            d["coord"].setdefault(w[1], []).append(f(w[3]))
        elif k == "value":
            d["value"][",".join(w[1:6])] = f(w[6])
        elif k == "fill":
            d["fill"].append((",".join(w[1:6]), f(w[6]), f(w[7])))
        elif k == "btime":
            d["btime"].append(f(w[2]))
        elif k in ("preamble", "blockline"):
            d[k].append(line.split(" ", 2)[2])
        elif k == "provenance":
            d["prov"][w[1]] = w[2]
        elif k == "provenance_value":
            d["provv"][w[1]] = f(w[2])
        elif k == "explicit":
            d["explicit"][w[1]] = w[2] == "T"
        else:
            d["lines"].append(line)
    return d


def scalar(d, key):
    """The rest of the dump line that opens with `key `."""
    hits = [ln[len(key) + 1:] for ln in d["lines"] if ln.startswith(key + " ")]
    assert len(hits) == 1, (key, hits)
    return hits[0]


def check_common(d, e):
    assert scalar(d, "form") == e["form"]
    g = e["gravity"]
    assert scalar(d, "gravity law") == g["law"]
    if g["law"] == "stated":
        assert f(scalar(d, "gravity g0")) == f(g["g0"])
        assert f(scalar(d, "gravity reff")) == f(g["reff"])
    assert set(d["prov"]) == set(e["provenance"])
    for key, val in e["provenance"].items():
        if key == "when":
            assert d["prov"][key] == val
        else:
            assert d["provv"][key] == f(val), key
    c = e["composition"]
    assert int(scalar(d, "composition rows")) == len(c["z"])
    assert d["comp"] == [[f(z), f(g), f(r)]
                         for z, g, r in zip(c["z"], c["gamma"], c["R"])]
    if "rows" in c:
        assert c["rows"] == len(c["z"])
    want = [[f(a["z"]), f(a["gamma"]), f(a["R"])] for a in e.get("composition_at", [])]
    assert d["gas"] == want


def check_column(d, e):
    assert scalar(d, "layout") == LAYOUT[e["layout"]]
    s = e.get("static")
    assert int(scalar(d, "static rows")) == (s["rows"] if s else 0)
    if s:
        names = s["names"]
        assert scalar(d, "static T") == ("T" if "T" in names else "F")
        cols = [s[n] for n in names]
        assert d["static"] == [[f(x) for x in row] for row in zip(*cols)]
    r = e.get("records")
    assert int(scalar(d, "records count")) == (r["count"] if r else 0)
    if r:
        assert scalar(d, "records uv") == ("T" if "u" in r["names"] else "F")
        assert [t for t, _ in d["record"]] == [f(t) for t in r["t"]]
        assert [n for _, n in d["record"]] == [b["rows"] for b in r["blocks"]]
        rows = []
        for n, b in enumerate(r["blocks"], 1):
            cols = [b[name] for name in r["names"]]
            rows += [(n, [f(x) for x in row]) for row in zip(*cols)]
        assert d["recrow"] == rows


def check_lattice(d, e):
    assert int(scalar(d, "hdr")) == e["hdr"]
    assert int(scalar(d, "size")) == e["size"]
    assert int(scalar(d, "body_offset")) == e["hdr"]
    assert int(scalar(d, "block_offset")) == e["hdr"] - 240
    assert d["preamble"] == e["preamble_lines"]
    assert d["blockline"] == e["block_lines"]
    assert int(scalar(d, "block_line")) == len(e["preamble_lines"]) + 1
    b = e["block"]
    assert scalar(d, "block dims").split() == [
        str(b[k]) for k in ("Nxwind", "Nywind", "Nzwind", "Ntwind")]
    assert int(scalar(d, "block grid")) == b["i_grid"]
    assert [f(x) for x in scalar(d, "block time").split()] == \
        [f(x) for x in b["time_h"]]
    if b["when"] is None:
        assert scalar(d, "block when") == "none"
    else:
        assert scalar(d, "block when") == f'{b["when_date"]} {b["when_ut_s"]}'

    if b["f107"] is None:
        assert scalar(d, "block f107") == "none"
    else:
        assert f(scalar(d, "block f107")) == f(b["f107"])
    assert int(scalar(d, "variables")) == len(e["variables"])
    if e["dt_wind_s"] is None:
        assert scalar(d, "dt") == "none"
        assert d["btime"] == []
    else:
        assert f(scalar(d, "dt")) == f(e["dt_wind_s"])
        assert d["btime"] == [f(t) for t in e["block_times_s"]]
    assert sorted(a for a, x in d["explicit"].items() if x) == \
        sorted(e["explicit_axes"])
    naxes = sum({"x": b["Nxwind"], "y": b["Nywind"], "z": b["Nzwind"]}[a]
                for a in e["explicit_axes"])
    assert int(scalar(d, "frames_offset")) == e["hdr"] + 4 * naxes
    for axis in "xyz":
        want = e["coords"][axis]
        if want is None:
            assert axis not in d["coord"], axis
        else:
            assert d["coord"][axis] == [f(x) for x in want], axis
    assert d["value"] == {k: f(v) for k, v in e["values"].items()}
    assert sorted(d["fill"]) == sorted(
        (f'{x["n"]},{x["var"]},{x["i"]},{x["j"]},{x["k"]}', f(x["stored"]),
         f(x["returned"])) for x in e["fills"])


@needs_probe
@pytest.mark.parametrize("name", sorted(EXPECTED["known"]))
def test_known_value_file(name):
    e = EXPECTED["known"][name]
    args = ["-dump", os.path.join(CORPUS, name), "-all"]
    if "faces_m" in e:
        args += ["-faces"] + [repr(float(x)) for x in e["faces_m"]]
    for a in e.get("composition_at", []):
        args += ["-z", a["z"]]
    rc, out = run(args)
    assert rc == 0, out
    assert "ERROR" not in out
    d = parse(out)
    check_common(d, e)
    if e["form"] == "column":
        check_column(d, e)
    else:
        check_lattice(d, e)


def holds(msg, word):
    """word stands in msg, not as the head of a longer number or rule."""
    return re.search(re.escape(word) + r"(?![0-9A-Za-z-])", msg) is not None


@needs_probe
@pytest.mark.parametrize("name", sorted(EXPECTED["malformed"]))
def test_malformed_file(name):
    e = EXPECTED["malformed"][name]
    path = os.path.join(CORPUS, name)
    args = ["-dump", path]
    if "context" in e:
        args += ["-faces"] + [repr(float(x)) for x in e["context"]["faces_m"]]
    rc, out = run(args)
    assert rc == 1, out
    lines = [ln for ln in out.splitlines() if "ERROR" in ln]
    assert len(lines) == 1 and lines[0].startswith("ERROR: "), out
    words = [path] + e["contains"][1:]
    for w in words:
        assert holds(lines[0], w), (w, lines[0])
    assert f': {e["location"]}: rule {e["rule"]}: ' in lines[0], lines[0]


@needs_probe
def test_absent_file(tmp_path):
    path = str(tmp_path / "background.neutral")
    rc, out = run(["-dump", path])
    assert rc == 1
    assert out.startswith("ERROR: " + path + ": ") and holds(out, "rule absent")
    assert out.count("ERROR") == 1


@needs_probe
@pytest.mark.parametrize("name", sorted(EXPECTED["known"]))
def test_probe_known_value_file(name):
    """nf_probe() returns the form, the law, the records and the clock."""
    e = EXPECTED["known"][name]
    args = ["-dump", os.path.join(CORPUS, name), "-probe"]
    for a in e.get("composition_at", []):
        args += ["-z", a["z"]]
    rc, out = run(args)
    assert rc == 0, out
    assert "ERROR" not in out
    d = parse(out)
    check_common(d, e)
    if e["form"] == "column":
        assert scalar(d, "layout") == LAYOUT[e["layout"]]
        s = e.get("static")
        assert int(scalar(d, "static rows")) == (s["rows"] if s else 0)
        r = e.get("records")
        assert int(scalar(d, "records count")) == (r["count"] if r else 0)
        if r:
            assert scalar(d, "records uv") == ("T" if "u" in r["names"] else "F")
            assert [t for t, _ in d["record"]] == [f(t) for t in r["t"]]
            assert [n for _, n in d["record"]] == [b["rows"] for b in r["blocks"]]
        assert d["static"] == [] and d["recrow"] == []
    else:
        b = e["block"]
        assert int(scalar(d, "hdr")) == e["hdr"]
        assert scalar(d, "block dims").split() == [
            str(b[k]) for k in ("Nxwind", "Nywind", "Nzwind", "Ntwind")]
        assert int(scalar(d, "block grid")) == b["i_grid"]
        assert [f(x) for x in scalar(d, "block time").split()] == \
            [f(x) for x in b["time_h"]]
        if b["when"] is None:
            assert scalar(d, "block when") == "none"
        else:
            assert scalar(d, "block when") == f'{b["when_date"]} {b["when_ut_s"]}'
        if e["dt_wind_s"] is None:
            assert scalar(d, "dt") == "none"
        else:
            assert f(scalar(d, "dt")) == f(e["dt_wind_s"])
            assert d["btime"] == [f(t) for t in e["block_times_s"]]
        assert d["value"] == {} and "coord" not in out


BODY_RULES = ("size", "byte-order", "finite", "temperature", "pressure",
              "increasing")


@needs_probe
@pytest.mark.parametrize("name", sorted(
    n for n, e in EXPECTED["malformed"].items()
    if n.startswith("bad_lattice_") and e["rule"] in BODY_RULES))
def test_probe_never_reads_the_body(name):
    rc, out = run(["-dump", os.path.join(CORPUS, name), "-probe"])
    assert rc == 0, out
    assert "ERROR" not in out


@needs_probe
@pytest.mark.parametrize("name", sorted(
    n for n, e in EXPECTED["malformed"].items()
    if e["rule"] not in BODY_RULES + ("coverage", "top-face", "faces")))
def test_probe_text_stops(name):
    """Within its reach nf_probe() names the rule and location nf_read() names."""
    e = EXPECTED["malformed"][name]
    path = os.path.join(CORPUS, name)
    rc, out = run(["-dump", path, "-probe"])
    lines = [ln for ln in out.splitlines() if "ERROR" in ln]
    if e["rule"] in ("tokens", "number", "comma", "slash", "asterisk",
                     "d-exponent", "finite", "temperature", "increasing",
                     "gamma", "gas-constant") and \
            int(e["location"].split()[1]) > _composition_end(path):
        # a value rule of a #static or records row: counted, not read
        assert rc == 0, out
        return
    assert rc == 1, out
    assert len(lines) == 1, out
    assert f': {e["location"]}: rule {e["rule"]}: ' in lines[0], lines[0]


def _composition_end(path):
    """The last line of the #composition rows of a column file."""
    with open(path, "rb") as fh:
        text = fh.read().decode("ascii", "replace").split("\n")
    end, inside = len(text), False
    for n, line in enumerate(text, 1):
        if line.startswith("#composition"):
            inside = True
        elif inside and line.startswith("#") and not line.startswith("# "):
            return n - 1
    return end
