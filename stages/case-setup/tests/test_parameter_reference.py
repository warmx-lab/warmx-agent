"""The generated parameter reference: doc/source/user/parameter_reference.rst.

``gen_catalog.py`` renders the schema twice -- the Markdown catalog the staged
tooling under ``skill/`` resolves a parameter against, and this RST page, the
exhaustive reference in the user manual.  Two properties have to hold and
neither is covered elsewhere:

  * ``check_single_source.py`` sweeps ``skill/`` only, and only ``.py``/``.md``/
    ``.inp`` files, so a ``.rst`` page under ``doc/`` is outside that gate.  The
    byte-identity arm below is therefore the ONLY thing standing between the
    page and a second, hand-edited parameter catalog that drifts from the
    schema.  It renders both artifacts into a temporary directory (patching
    BOTH output paths, so the suite never writes into the live tree) and
    compares them with the committed files.

  * The schema prose is authored as Markdown and contains characters docutils
    reads as inline markup, so the page can only be correct if every string
    that leaves the schema is escaped.  The parse arm runs the committed page
    through docutils at ``halt_level=2``: any construct that would fail the
    documentation build raises here instead.
"""
import io
import os
import re

import pytest

import gen_catalog
import schema_io


HERE = os.path.dirname(os.path.abspath(__file__))
CASE_DIR = os.path.normpath(os.path.join(HERE, ".."))
REPO = os.path.normpath(os.path.join(CASE_DIR, "..", "..", ".."))
CATALOG = os.path.join(REPO, "skill", "warmx", "reference",
                       "warmx-inp-parameters.md")
REFERENCE = os.path.join(REPO, "doc", "source", "user",
                         "parameter_reference.rst")

# A definition term: the key alone, as an inline literal, in column 1.
TERM = re.compile(r"^``([A-Za-z_][A-Za-z0-9_]*)``$")


def _render(monkeypatch, tmp_path):
    """Both catalogs, rendered into tmp_path.

    ``main()`` writes two files now, so patching only ``OUT`` (what the older
    single-artifact helper did) would leave the RST write pointed at the live
    ``doc/`` tree.  Both constants are patched here."""
    md = tmp_path / "catalog.md"
    rst = tmp_path / "reference.rst"
    monkeypatch.setattr(gen_catalog, "OUT", str(md))
    monkeypatch.setattr(gen_catalog, "RST_OUT", str(rst))
    gen_catalog.main()
    return md.read_text(), rst.read_text()


# --------------------------------------------------------------------------
# the two generated artifacts must match a fresh render
# --------------------------------------------------------------------------
@pytest.mark.skipif(not (os.path.isfile(CATALOG) and os.path.isfile(REFERENCE)),
                    reason="generated catalog or reference absent")
def test_both_generated_catalogs_match_a_fresh_render(tmp_path, monkeypatch):
    md, rst = _render(monkeypatch, tmp_path)
    assert md == io.open(CATALOG, encoding="utf-8").read(), (
        "warmx-inp-parameters.md is stale -- re-run scripts/gen_catalog.py")
    assert rst == io.open(REFERENCE, encoding="utf-8").read(), (
        "doc/source/user/parameter_reference.rst is stale -- re-run "
        "scripts/gen_catalog.py")


@pytest.mark.skipif(not os.path.isfile(REFERENCE), reason="reference absent")
def test_the_reference_declares_itself_generated():
    """The page lives outside check_single_source.py's sweep, so it carries the
    sentinel and the regeneration instruction in its own text."""
    text = io.open(REFERENCE, encoding="utf-8").read()
    assert gen_catalog.RST_SENTINEL in text
    assert "gen_catalog.py" in text
    assert "do not hand-edit" in text


def test_redirecting_one_output_redirects_the_pair(tmp_path, monkeypatch):
    """A render is a pair of artifacts, and an older single-artifact helper
    patches only ``OUT``.  If the RST write stayed pinned to the committed page
    such a caller would rewrite it in place, and a stale page would be silently
    refreshed instead of failing the identity check above -- the suite would
    then be certifying whatever it had just written."""
    monkeypatch.setattr(gen_catalog, "OUT", str(tmp_path / "catalog.md"))
    # the path is asserted BEFORE the write: a pinned path would otherwise
    # overwrite the committed page before this test could notice
    assert gen_catalog.rst_output_path() == str(
        tmp_path / "parameter_reference.rst")
    gen_catalog.main()
    assert (tmp_path / "parameter_reference.rst").is_file()
    # an explicit RST redirect still wins
    monkeypatch.setattr(gen_catalog, "RST_OUT", str(tmp_path / "named.rst"))
    assert gen_catalog.rst_output_path() == str(tmp_path / "named.rst")


# --------------------------------------------------------------------------
# coverage: every schema key is documented exactly once
# --------------------------------------------------------------------------
@pytest.mark.skipif(not os.path.isfile(REFERENCE), reason="reference absent")
def test_every_schema_key_is_one_definition_term():
    P = schema_io.load_schema()["parameters"]
    terms = []
    for line in io.open(REFERENCE, encoding="utf-8").read().splitlines():
        m = TERM.match(line)
        if m:
            terms.append(m.group(1))
    dupes = sorted(k for k in set(terms) if terms.count(k) > 1)
    assert not dupes, "keys documented more than once: %s" % dupes
    missing = sorted(set(P) - set(terms))
    assert not missing, "keys with no entry: %s" % missing
    extra = sorted(set(terms) - set(P))
    assert not extra, "entries for keys the schema does not declare: %s" % extra
    assert len(terms) == len(P)


# --------------------------------------------------------------------------
# the page must parse: escaping is what makes generated prose valid RST
# --------------------------------------------------------------------------
def _parse(text):
    """Parse RST, raising on anything at WARNING level or worse.

    ``:doc:`` is a Sphinx role, unknown to bare docutils, so it is registered as
    a literal for the duration of the parse; everything else on the page is
    plain docutils and is checked as the documentation build would check it."""
    from docutils import nodes
    from docutils.core import publish_doctree
    from docutils.parsers.rst import roles

    def _role(name, rawtext, text, lineno, inliner, options={}, content=[]):
        return [nodes.literal(rawtext, text)], []

    for name in ("doc", "ref"):
        roles.register_local_role(name, _role)
    return publish_doctree(text, settings_overrides={
        "report_level": 2, "halt_level": 2, "file_insertion_enabled": False,
        "warning_stream": io.StringIO()})


@pytest.mark.skipif(not os.path.isfile(REFERENCE), reason="reference absent")
def test_the_reference_parses_as_rst():
    docutils = pytest.importorskip("docutils")
    assert docutils  # the import is the guard
    _parse(io.open(REFERENCE, encoding="utf-8").read())


def test_the_escaper_neutralises_every_inline_markup_construct():
    """The four constructs measured on the committed schema prose (29 keys carry
    ``*``, 11 carry ``|``, one family intro is written with Markdown code
    spans), each of which failed a strict documentation build before the
    escaper existed."""
    cases = {
        # only the reference-forming underscore is escaped: the one inside
        # "i_scale" sits between two alphanumerics and is ordinary text
        "i_scale_* semantics": r"i_scale\_\* semantics",
        "|b| is the field magnitude": r"\|b\| is the field magnitude",
        "a_b stays plain": "a_b stays plain",
        "trailing_": "trailing\\_",
        "back\\slash": "back\\\\slash",
    }
    for raw, want in cases.items():
        assert gen_catalog.rst_escape(raw) == want, raw
    # a Markdown code span becomes an RST literal, not interpreted text
    assert gen_catalog.md_to_rst("use `i_cleanse=0` here") == \
        "use ``i_cleanse=0`` here"
    _parse("\n".join([
        "Title", "=====", "",
        gen_catalog.md_to_rst("i_scale_* with |b| and `i_cleanse=0`"), ""]))
