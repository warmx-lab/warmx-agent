"""The restricted YAML subset reads what PyYAML reads and refuses the rest.

Recurring task: guards skill/warmx/scripts/yaml_subset.py, the one reader and
writer of the repository's hand-edited YAML (develop's doc map, manuscript
projects), whenever a rule of the subset, load(), dump() or the command line
changes.  Each case plants a text or an object.  The parity cases compare with
PyYAML's safe_load on seeded random inputs where the interpreter has PyYAML (the
site interpreter does; elsewhere they are reported as skipped); the system-python
case compiles and runs the module under /usr/bin/python3, the oldest interpreter
it serves, where that exists.
"""
import os
import random
import subprocess
import sys

import pytest

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
import yaml_subset as ys  # noqa: E402

MODULE = os.path.join(SCRIPTS, "yaml_subset.py")
SYSTEM_PYTHON = "/usr/bin/python3"


def same(a, b):
    return ys._same(a, b)


def refused(text):
    with pytest.raises(ys.YamlSubsetError) as e:
        ys.load(text, "f.yaml")
    return e.value


# ------------------------------------------------------------------ load
EVERY_FORM = """\
# a full-line comment before the document
schema_version: 1
count: -0
ratio: 0.5
neg: -1.25
on_flag: true
off_flag: false
nothing: null
empty:
words:
  # a comment inside a list
  - plain text
  - a:b
  - x#y
  - don't
  - http://host/x
  - -x
  - ?x
  - :x
  - ''
  - 'it''s'
  - "a: b"
flow: [a, 'b, c', "d", 1, 2.5, null, true]
none_flow: []
nested:
  inner:
    deeper: v
rows:
  - name: r1
    match:
      - src/*.f
    note: |-
      kept
        indented
  - name: r2
"""


def test_a_document_of_every_admitted_form_loads():
    assert same(ys.load(EVERY_FORM, "f.yaml"), {
        "schema_version": 1, "count": 0, "ratio": 0.5, "neg": -1.25, "on_flag": True,
        "off_flag": False, "nothing": None, "empty": None,
        "words": ["plain text", "a:b", "x#y", "don't", "http://host/x", "-x", "?x", ":x", "",
                  "it's", "a: b"],
        "flow": ["a", "b, c", "d", 1, 2.5, None, True], "none_flow": [],
        "nested": {"inner": {"deeper": "v"}},
        "rows": [{"name": "r1", "match": ["src/*.f"], "note": "kept\n  indented"},
                 {"name": "r2"}]})


@pytest.mark.parametrize("text,want", [
    ("a: |\n  x\n    y\n", "x\n  y\n"),
    ("a: |-\n  x\n\n  y\n", "x\n\ny"),
    ("a: >\n  one\n  two\n", "one two\n"),
    ("a: >\n  p1\n\n  p2\n", "p1\np2\n"),
    ("a: >\n  p1\n\n\n  p2\n", "p1\n\np2\n"),
    ("a: |\n\n  x\n", "\nx\n"),
    ("a: |\n  x\n\n\nb: 1\n", "x\n"),
    ("a: |\nb: 1\n", ""),
    ("a: |\n  x", "x"),
    ("a: >\n  x\n  ", "x\n"),
    ("a: |\n  x  \n", "x  \n"),
    ("a: |-\n  x\n# a comment after the block\n", "x"),
])
def test_block_scalars_read_as_pyyaml_reads_them(text, want):
    assert ys.load(text)["a"] == want


def test_block_scalars_as_list_items_and_in_an_item_mapping():
    assert ys.load("- |\n  x\n- >\n  a\n  b\n- s: |-\n    y\n  t: 1\n") == [
        "x\n", "a b\n", {"s": "y", "t": 1}]


@pytest.mark.parametrize("token,want", [
    ("0", 0), ("-0", 0), ("12", 12), ("-7", -7), ("0.5", 0.5), ("-1.25", -1.25),
    ("true", True), ("false", False), ("null", None), ("inf", "inf"), ("e", "e"),
    ("abc", "abc"), ("8e36d21d", "8e36d21d"), ("a, b", "a, b"), ("C#", "C#"),
])
def test_admitted_bare_scalars_take_their_stated_type(token, want):
    assert same(ys.load("k: %s\n" % token)["k"], want)


@pytest.mark.parametrize("token", [
    "yes", "No", "ON", "off", "y", "N", "yEs", "True", "NULL", "FALSE", "~",
    "0b1", "0x1F", "0o7", "012", "1_000", "1:20", ".5", "1.", "1.0e+5", ".inf", "-.Inf",
    ".nan", "2026-11-23", "<<", "=",
    "1.0e5", "+1", "1-2", "...", "-",
    "&a", "*a", "!t", "!!str x", "%x", "@x", "`x", "#x", ",x", "]x", "}x",
    "- x", "? x", ": x", "a: b", "a #b", "a:",
])
def test_bare_scalars_yaml_would_type_or_misread_are_refused(token):
    e = refused("k: %s\n" % token)
    assert e.line == 1 and "quote it" in e.message, e


@pytest.mark.parametrize("token", ["a?b", "a[b", "b}", ":x"])
def test_a_flow_item_that_pyyaml_splits_is_refused(token):
    assert "flow list" in refused("k: [a, %s]\n" % token).message


@pytest.mark.parametrize("text,want", [
    ("k: 'yes'\n", "yes"), ("k: '1'\n", "1"), ("k: 'it''s'\n", "it's"),
    ('k: "a: b"\n', "a: b"), ("k: '2026-11-23'\n", "2026-11-23"), ("k: ''\n", ""),
    ("k: \"x'y\"\n", "x'y"), ("k: '(:math:`\\tau` 9.7'\n", "(:math:`\\tau` 9.7"),
])
def test_quoting_keeps_a_value_a_string(text, want):
    assert ys.load(text)["k"] == want


@pytest.mark.parametrize("text,line,fragment", [
    ("a:\n\tb: 1\n", 2, "tab"),
    ("a: 'x\ty'\n", 1, "tab"),
    ("a: 1\r\n", 1, "carriage return"),
    ("a: \u0085x\n", 1, "U+0085"),
    ("\ufeffa: 1\n", 1, "U+FEFF"),
    ("a: x\x07\n", 1, "U+0007"),
    ("a: {b: 1}\n", 1, "flow mapping"),
    ("? a\n: 1\n", 1, "complex key"),
    ("---\na: 1\n", 1, "document marker"),
    ("a: 1\n...\n", 2, "document marker"),
    ("%YAML 1.1\na: 1\n", 1, "directive"),
    ("a: |+\n  x\n", 1, "block scalar header '|+'"),
    ("a: >-\n  x\n", 1, "block scalar header '>-'"),
    ("a: >+\n  x\n", 1, "block scalar header '>+'"),
    ("a: |2\n  x\n", 1, "block scalar header '|2'"),
    ("a: | # c\n  x\n", 1, "block scalar header"),
    ("a: >x\n", 1, "block scalar header '>x'"),
    ("a: |\n  x\n  # y\n", 3, "beginning with #"),
    ("a: |\n  x\n    # y\n", 3, "beginning with #"),
    ("a: >\n  x\n    y\n", 3, "more-indented line inside a folded"),
    ("a: |\n    x\n", 2, "indented 4 spaces; its block takes 2"),
    ("a: |\n #x\n", 2, "indented 1 spaces; its block takes 2"),
    ("a: |\n      \n  x\n", 2, "blank line of 6 spaces"),
    ("a: 1\na: 2\n", 2, "duplicate key"),
    ("a:\n- b\n", 2, "list item where a key is expected"),
    ("a:\n    b: 1\n", 2, "indented 4 spaces where 2"),
    ("a: x\n  y\n", 2, "not continued"),
    ("a:\n  b: 1\n   c: 2\n", 3, "indented 3 spaces where 2"),
    ("a:\n  x y\n", 2, "a nested block is a mapping or a list"),
    ("a: 'x\n", 1, "unterminated single-quoted"),
    ('a: "x\n', 1, "unterminated double-quoted"),
    ("a: 'x' y\n", 1, "text after a quoted scalar"),
    ('a: "x\\y"\n', 1, "backslash"),
    ("- - a\n", 1, "list inside a list item"),
    ("- \n", 1, "empty list item"),
    ("-  a\n", 1, "more than one space"),
    ("a: 1\nb:c\n", 2, "expected `key: value`"),
    ("'a': 1\n", 1, "quoted key"),
    ("1: x\n", 1, "outside [A-Za-z_]"),
    ("yes: 1\n", 1, "key 'yes'"),
    ("Null: 1\n", 1, "key 'Null'"),
    ("plain\n", 1, "the document is a mapping or a list"),
    ("  a: 1\n", 1, "first line is indented"),
    ("a: 1\n- b\n", 2, "list item where a key is expected"),
    ("- a\nb: 1\n", 2, "content after the document's top-level block"),
    ("a: [b, c\n", 1, "does not close"),
    ("a: [b, c[d]]\n", 1, "bracket"),
    ("a: [b, , c]\n", 1, "empty item"),
    ("a: [b, ]\n", 1, "trailing comma"),
    ("a: ['b' c]\n", 1, "text after a quoted item"),
])
def test_a_text_outside_the_subset_is_refused_at_its_line(text, line, fragment):
    e = refused(text)
    assert (e.name, e.line) == ("f.yaml", line) and fragment in e.message, e


@pytest.mark.parametrize("text", ["", "\n", "# only a comment\n\n"])
def test_an_empty_document_is_none(text):
    assert ys.load(text) is None


def test_a_refusal_is_a_value_error_naming_file_and_line():
    e = refused("a: 1\na: 2\n")
    assert isinstance(e, ValueError)
    assert str(e).startswith("f.yaml:2: the key 'a' a second time")


def test_load_file_names_the_path_and_refuses_text_that_is_not_utf8(tmp_path):
    good, bad = tmp_path / "good.yaml", tmp_path / "bad.yaml"
    good.write_text("a: [1, two]\n")
    bad.write_bytes(b"a: 1\nb: \xff\n")
    assert ys.load_file(str(good)) == {"a": [1, "two"]}
    with pytest.raises(ys.YamlSubsetError) as e:
        ys.load_file(str(bad))
    assert (e.value.name, e.value.line) == (str(bad), 2) and "not UTF-8" in e.value.message
    with pytest.raises(OSError):
        ys.load_file(str(tmp_path / "absent.yaml"))


# ------------------------------------------------------------------ dump
DUMP_OBJ = {
    "schema_version": 1, "id": "model", "flag": True, "none": None, "ratio": 0.5,
    "words": ["yes", "1", "it's", "a: b", "", " pad", "plain text", "2026-11-23"],
    "empty": [], "nested": {"k": "v"},
    "items": [{"name": "r1", "match": ["src/*.f"]}, {"name": "r2", "note": "x"}],
    "text": "line one\nline two\n", "strip": "a\n\n  b",
    "blocks": ["x\ny", {"s": "p\nq\n"}],
}
DUMP_TEXT = """\
schema_version: 1
id: model
flag: true
none: null
ratio: 0.5
words:
  - 'yes'
  - '1'
  - it's
  - 'a: b'
  - ''
  - ' pad'
  - plain text
  - '2026-11-23'
empty: []
nested:
  k: v
items:
  - name: r1
    match:
      - src/*.f
  - name: r2
    note: x
text: |
  line one
  line two
strip: |-
  a

    b
blocks:
  - |-
    x
    y
  - s: |
      p
      q
"""


def test_dump_writes_block_form_that_loads_back():
    assert ys.dump(DUMP_OBJ) == DUMP_TEXT
    assert same(ys.load(DUMP_TEXT), DUMP_OBJ)


@pytest.mark.parametrize("value,text", [
    (1e20, "100000000000000000000.0"), (1e-07, "0.0000001"), (-0.0, "-0.0"), (3.0, "3.0"),
    (12345678901234567890, "12345678901234567890"),
])
def test_dump_writes_numbers_in_the_admitted_forms(value, text):
    assert ys.dump({"v": value}) == "v: %s\n" % text
    assert same(ys.load(ys.dump({"v": value}))["v"], value)


@pytest.mark.parametrize("obj,fragment", [
    ({"a": "x\n\n"}, "trailing blank lines"),
    ({"a": " x\ny"}, "begins with a space"),
    ({"a": "\n x\ny"}, "begins with a space"),
    ({"a": "x \ny"}, "trailing spaces"),
    ({"a": "x\n# y"}, "begins with #"),
    ({"a": "x\ty"}, "a tab"),
    ({"a": "x\x00"}, "U+0000"),
    ({"a": "\n"}, "line breaks alone"),
    ({"a": float("nan")}, "non-finite"),
    ({"a": float("-inf")}, "non-finite"),
    ({"a": {}}, "empty mapping"),
    ({}, "empty mapping"),
    ([], "empty list at the top"),
    ({"a": [[1]]}, "a list inside a list"),
    ({"a": [[]]}, "a list inside a list"),
    ({"a": (1,)}, "type tuple"),
    ({1: "x"}, "the key 1"),
    ({"yes": 1}, "the key 'yes'"),
    ({"a b": 1}, "the key 'a b'"),
    ("text", "a mapping or a list, not str"),
])
def test_dump_refuses_what_has_no_form_in_the_subset(obj, fragment):
    with pytest.raises(ys.YamlSubsetError) as e:
        ys.dump(obj)
    assert fragment in e.value.message and e.value.line is None, e.value


def test_dump_verifies_that_its_text_loads_back(monkeypatch):
    monkeypatch.setattr(ys, "load", lambda text, name="<string>": {"a": 2})
    with pytest.raises(ys.YamlSubsetError) as e:
        ys.dump({"a": 1})
    assert "does not load back" in e.value.message


# ------------------------------------------------------------ command line
def _cli(*args, python=sys.executable):
    p = subprocess.run([python, "-I", MODULE] + list(args), stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, universal_newlines=True)
    return p.returncode, p.stdout


def test_the_command_line_exits_by_its_contract(tmp_path):
    good, bad = tmp_path / "good.yaml", tmp_path / "bad.yaml"
    good.write_text("a: 1\n")
    bad.write_text("a: 1\nb: yes\n")
    assert _cli(str(good)) == (0, "ok %s\n" % good)
    rc, out = _cli(str(good), str(bad))
    assert rc == 1 and out.splitlines()[1].startswith("[FAIL] %s:2: the bare scalar 'yes'" % bad)
    rc, out = _cli(str(bad), str(tmp_path / "absent.yaml"))
    assert rc == 2 and "cannot be read" in out
    assert _cli()[0] == 2
    rc, out = _cli("--help")
    assert rc == 0 and out.startswith("CLI: yaml_subset.py FILE...")


@pytest.mark.skipif(not os.path.isfile(SYSTEM_PYTHON), reason="no %s on this host" % SYSTEM_PYTHON)
def test_the_module_compiles_and_runs_under_the_system_python(tmp_path):
    p = subprocess.run([SYSTEM_PYTHON, "-I", "-c",
                        "import py_compile, sys; py_compile.compile(sys.argv[1], "
                        "cfile=sys.argv[2], doraise=True)", MODULE, str(tmp_path / "y.pyc")],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    assert p.returncode == 0, p.stdout
    doc = tmp_path / "doc.yaml"
    doc.write_text(EVERY_FORM)
    assert _cli(str(doc), python=SYSTEM_PYTHON) == (0, "ok %s\n" % doc)


# ------------------------------------------------------- parity with PyYAML
ALPHABET = (list("0123456789-+._:eExXbBoO") + list("aynYNtTfFolLuisr~<=")
            + list(" #'\"!&*%@`,[]{}?|>/\\"))


def _parity(yaml, texts):
    """(accepted, disagreements) of load() against yaml.safe_load over TEXTS."""
    accepted, bad = 0, []
    for text in texts:
        try:
            mine = ys.load(text)
        except ys.YamlSubsetError:
            continue
        accepted += 1
        try:
            theirs = yaml.safe_load(text)
        except Exception as e:  # any failure of PyYAML on an accepted text is a disagreement
            theirs = e
        if not same(mine, theirs):
            bad.append((text, mine, theirs))
    return accepted, bad


def _token(rng, n):
    return "".join(rng.choice(ALPHABET) for _ in range(rng.randint(1, n)))


def test_bare_and_flow_scalars_agree_with_pyyaml():
    yaml = pytest.importorskip("yaml")
    rng, texts = random.Random(20261123), []
    for _ in range(3000):
        tok = _token(rng, 8)
        texts += ["k: %s\n" % tok, "- %s\n" % tok, "k: [%s, %s]\n" % (tok, _token(rng, 4))]
    accepted, bad = _parity(yaml, texts)
    assert bad == [] and accepted > 3000, (accepted, bad[:5])
    words = ["a.b", "x-1", "src/a.f", "Zc", "warmx", "r_1", "a b", "k:v"]
    assert all(ys.load("k: %s\n" % w)["k"] == yaml.safe_load("k: %s\n" % w)["k"] == w
               for w in words)


def test_block_scalars_agree_with_pyyaml():
    yaml = pytest.importorskip("yaml")
    rng, texts = random.Random(17), []
    for _ in range(5000):
        owner = rng.choice([0, 2])
        lines = ["a:"] if owner else []
        lines.append(" " * owner + "b: " + rng.choice(["|", "|-", ">"]))
        n = owner + 2
        for _ in range(rng.randint(0, 5)):
            if rng.random() < 0.2:
                lines.append(" " * rng.randint(0, n + 2))
            else:
                ind = n + rng.choice([0, 0, 0, 1, 2]) if rng.random() < 0.9 else rng.randint(0, n)
                lines.append(" " * ind + "".join(rng.choice("ab #:'x ") for _ in range(
                    rng.randint(1, 5))))
        if rng.random() < 0.5:
            lines.append(" " * owner + "c: 1")
        texts.append("\n".join(lines) + ("\n" if rng.random() < 0.8 else ""))
    accepted, bad = _parity(yaml, texts)
    assert bad == [] and accepted > 1200, (accepted, bad[:5])


def test_line_structures_agree_with_pyyaml():
    yaml = pytest.importorskip("yaml")
    rng, texts = random.Random(5), []
    shapes = ["k{}: v", "k{}:", "- v", "- k{}: v", "- k{}:", "# c", "", "k{}: |", "- |",
              "k{}: >", "text", "k{}: [a, b]", "-", "k{}: 'q'", "  "]
    for _ in range(20000):
        texts.append("\n".join(" " * rng.choice([0, 0, 2, 2, 4, 4, 6, 1, 3])
                               + rng.choice(shapes).format(rng.randint(0, 3))
                               for _ in range(rng.randint(1, 7))) + "\n")
    accepted, bad = _parity(yaml, texts)
    assert bad == [] and accepted > 1000, (accepted, bad[:5])


def test_dumped_text_loads_to_the_same_object_under_pyyaml():
    yaml = pytest.importorskip("yaml")
    rng = random.Random(3)
    leaves = [None, True, False, 0, -3, 12345678901234567890, 0.5, -0.0, 1e20, 1e-7, "a",
              "x y", "it's", "1", "1.5", "yes", "", " a", "a ", "-x", "a: b", "#c", "1e5",
              "a\nb", "a\nb\n", "\nab", "a\n  b", "x\n\ny\n", "q'\"", "[x]", "{y}", "a,b",
              "null", "~", "2026-11-23", "0x1f", "-", "?", ":x", "@x"]

    def obj(depth):
        r = rng.random()
        if depth < 3 and r < 0.25:
            return {"k%d" % i: obj(depth + 1) for i in range(rng.randint(1, 3))}
        if depth < 3 and r < 0.4:
            return [obj(depth + 1) for _ in range(rng.randint(0, 3))]
        return rng.choice(leaves)

    written, bad = 0, []
    for _ in range(2000):
        o = {"r": obj(0)}
        try:
            text = ys.dump(o)
        except ys.YamlSubsetError:
            continue
        written += 1
        if not same(yaml.safe_load(text), o):
            bad.append((text, o))
    assert bad == [] and written > 500, (written, bad[:3])
