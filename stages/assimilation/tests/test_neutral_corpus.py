"""The background.neutral test corpus against its generator and its specification.

Recurring task: every change of the corpus under tests/fixtures/neutral/, of its
generator build_corpus.py or of the stop table of
skill/stages/assimilation/reference/background-neutral.md is held here: the generator
rewrites the committed corpus byte for byte, and every stop of the specification has a
malformed file in expected.json or a stated reason for having none.
"""
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CORPUS = os.path.join(HERE, "fixtures", "neutral")
SPEC = os.path.normpath(os.path.join(HERE, "..", "reference", "background-neutral.md"))
OWN = {"build_corpus.py", "README.md"}


def _corpus_files(d):
    return sorted(f for f in os.listdir(d)
                  if f not in OWN and not f.startswith(".") and f != "__pycache__")


def test_the_generator_rewrites_the_committed_corpus_byte_for_byte(tmp_path):
    out = tmp_path / "corpus"
    subprocess.run([sys.executable, "-I", os.path.join(CORPUS, "build_corpus.py"),
                    "--out", str(out)], check=True, capture_output=True)
    made, kept = _corpus_files(str(out)), _corpus_files(CORPUS)
    assert made == kept, (sorted(set(made) ^ set(kept)))
    differ = [f for f in made
              if (out / f).read_bytes() != open(os.path.join(CORPUS, f), "rb").read()]
    assert not differ, differ


def _spec_stops():
    """The rule identifiers of the specification's stop table."""
    text = open(SPEC, encoding="utf-8").read()
    section = text.split("\n## Stops\n", 1)[1].split("\n## ", 1)[0]
    return re.findall(r"^\| `([a-z0-9-]+)` \|", section, flags=re.M)


def test_every_stop_of_the_specification_has_a_case_or_a_reason():
    exp = json.load(open(os.path.join(CORPUS, "expected.json"), encoding="ascii"))
    stops = _spec_stops()
    assert len(stops) == len(set(stops)) and len(stops) > 40
    cased = {e["rule"] for e in exp["malformed"].values()}
    reasoned = {e["rule"] for e in exp["not_in_corpus"]}
    assert not cased & reasoned
    assert cased | reasoned == set(stops), sorted((cased | reasoned) ^ set(stops))
    for name, e in exp["malformed"].items():
        assert os.path.isfile(os.path.join(CORPUS, name)), name
        assert e["base"] in exp["known"], name
        assert e["contains"][:3] == [name, e["location"], "rule " + e["rule"]], name


def test_every_known_value_file_states_its_values():
    exp = json.load(open(os.path.join(CORPUS, "expected.json"), encoding="ascii"))
    forms = {}
    for name, e in exp["known"].items():
        assert os.path.isfile(os.path.join(CORPUS, name)), name
        forms.setdefault(e["form"], []).append(e)
        if e["form"] == "lattice":
            nx, ny, nz, nt = (e["block"][k] for k in ("Nxwind", "Nywind", "Nzwind",
                                                      "Ntwind"))
            assert len(e["values"]) == nt * len(e["variables"]) * nz * ny * nx, name
            assert os.path.getsize(os.path.join(CORPUS, name)) == e["size"], name
    assert {e["layout"] for e in forms["column"]} == {
        "static u v T", "static u v, T records", "T, u and v records"}
    assert any(len(e["composition"]["z"]) == 1 for e in forms["column"])
    laws = {e["gravity"]["law"] for e in forms["column"] + forms["lattice"]}
    assert laws == {"default", "stated", "zero"}
    assert {e["block"]["pressure"] for e in forms["lattice"]} == {1}
    assert all(e["variables"] == ["U", "V", "T", "p"] for e in forms["lattice"])
    clocks = {(e["block"]["Ntwind"] > 1, bool(e["explicit_axes"]))
              for e in forms["lattice"]}
    assert {c[0] for c in clocks} == {False, True}
    assert {c[1] for c in clocks if c[0]} == {False, True}
