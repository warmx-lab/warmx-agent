"""Gate: the user manual's authoring pages stay true to the shipped tree.

Three drift classes are pinned here, all of which had actually occurred
before the manual gained an authoring chapter:

1. The manual reproduces shipped example decks as literal blocks and calls
   them verbatim.  A deck edited without the page being updated would leave
   the manual teaching a deck nobody can reproduce, so every such block is
   compared against the shipped file.  A block is claimed -- and therefore
   gated -- by an reStructuredText comment written directly above it:

       .. Verbatim deck from skill/examples/Packet2/warmx.inp
       .. Verbatim excerpt from skill/examples/IonoQuiet/warmx.inp

   ``deck`` means the block is the whole file, byte for byte.  ``excerpt``
   means every line of the block is a line of that file, quoted verbatim
   and in file order, with lines in between omitted -- which is what makes
   an excerpt honest without forcing it to be contiguous.  A page that
   quotes a deck without the comment is not gated, so write the comment.
2. The getting-started chapter named an examples directory that does not
   exist (``~/warmx/examples/Packet1``).  Every ``skill/examples/<name>``
   path token written on ANY user page must resolve to a real directory.
3. The Examples chapter advertised pages for cases that were never
   written.  Its index must name every shipped example directory, and it
   must not carry a toctree entry whose page file is absent.
4. A rate written in plain text as ``(32/35)*(|w| + c)/dz`` opened a
   reStructuredText substitution reference (a bar after an opening
   parenthesis), which the documentation build stated as a warning, an
   undefined substitution.  Every user page is parsed with docutils, and
   none may reference a substitution it does not define.

The module SKIPS when the doc tree or the example tree is absent, so the
suite still runs green on a machine that carries only the scripts.
"""
import os
import re

import pytest

from conftest import EXAMPLES

REPO = os.path.normpath(os.path.join(os.path.dirname(EXAMPLES), ".."))
USER = os.path.join(REPO, "doc", "source", "user")
CONFIGURING = os.path.join(USER, "configuring.rst")
RUNNING = os.path.join(USER, "running.rst")
EX_INDEX = os.path.join(USER, "examples", "index.rst")
PACKET2 = os.path.join(EXAMPLES, "Packet2", "warmx.inp")

pytestmark = pytest.mark.skipif(
    not (os.path.isdir(USER) and os.path.isdir(EXAMPLES)),
    reason="doc tree or example tree not present")


def _read(path):
    with open(path) as fh:
        return fh.read()


def user_pages():
    """Every .rst page of the user chapter, including the examples pages."""
    out = []
    for root, _dirs, files in os.walk(USER):
        for name in sorted(files):
            if name.endswith(".rst"):
                out.append(os.path.join(root, name))
    return sorted(out)


_CLAIM = re.compile(r"^\.\. Verbatim (deck|excerpt) from "
                    r"(skill/examples/[^\s]+)(?:\s|$)")


def verbatim_claims(path):
    """Every gated literal block on a page, as (kind, deck path, lines).

    A claim is the comment line documented at the top of this module; the
    block it claims is the next literal block on the page -- the lines
    indented under the next paragraph (or line) ending in ``::``.
    """
    lines = _read(path).split("\n")
    claims = []
    for i, line in enumerate(lines):
        m = _CLAIM.match(line)
        if not m:
            continue
        kind, deck = m.group(1), m.group(2)
        j = i + 1
        while j < len(lines) and not lines[j].rstrip().endswith("::"):
            j += 1
        assert j < len(lines), (
            "%s: the '%s' claim at line %d is followed by no literal block"
            % (path, deck, i + 1))
        j += 1
        while j < len(lines) and not lines[j].strip():
            j += 1
        block = []
        while j < len(lines) and (not lines[j].strip()
                                  or lines[j].startswith("  ")):
            if not lines[j].strip():
                break
            block.append(lines[j][2:])
            j += 1
        assert block, "%s: the '%s' claim precedes an empty block" % (path,
                                                                     deck)
        claims.append((kind, deck, block))
    return claims


def all_verbatim_claims():
    out = []
    for page in user_pages():
        for kind, deck, block in verbatim_claims(page):
            out.append((page, kind, deck, block))
    return out


def _holds_a_deck(d):
    """True when a deck lives at `d` or ANYWHERE below it. A multi-case group
    nests its cases at whatever depth its axes need (NZ2D/W3_1536/ZonedWholeStep
    is two levels down, NZ2D/<window>/<direction>/<posture> three), and a
    fixed-depth probe silently dropped the deeper groups out of the index
    obligation below."""
    for _dirpath, dirnames, filenames in os.walk(d):
        dirnames[:] = [x for x in dirnames
                       if not x.startswith(".") and x != "__pycache__"]
        if "warmx.inp" in filenames:
            return True
    return False


def shipped_examples():
    """Every shipped example GROUP directory name (the top level only: a
    multi-case group such as NZ2D/ or ZoneMS/ is listed once, by its top name,
    however deep its own cases are nested)."""
    out = []
    for name in sorted(os.listdir(EXAMPLES)):
        d = os.path.join(EXAMPLES, name)
        if not os.path.isdir(d) or name.startswith("."):
            continue
        if _holds_a_deck(d):
            out.append(name)
    return out


def test_packet2_block_matches_the_shipped_deck():
    """The literal block under "The deck in full::" is Packet2's warmx.inp,
    byte for byte after the two-space literal-block indent is removed."""
    text = _read(CONFIGURING)
    marker = "The deck in full::\n"
    assert marker in text, "configuring.rst no longer introduces the deck block"
    body = text.split(marker, 1)[1]
    block = []
    started = False
    for line in body.split("\n"):
        if not line.strip():
            if started:
                break                      # the blank line ends the block
            continue                       # the blank line that opens it
        assert line.startswith("  "), (
            "unindented line inside the deck literal block: %r" % line)
        started = True
        block.append(line[2:])
    assert block, "the deck literal block is empty"
    shipped = _read(PACKET2).split("\n")
    if shipped and shipped[-1] == "":
        shipped.pop()
    assert block == shipped, (
        "configuring.rst's Packet2 block differs from %s at line %d"
        % (PACKET2, next((i + 1 for i, (a, b) in
                          enumerate(zip(block, shipped)) if a != b),
                         min(len(block), len(shipped)) + 1)))


_CLAIMS = all_verbatim_claims()


def test_the_verbatim_claim_population_is_not_empty():
    """Four blocks carry a claim marker today; losing the markers must fail,
    not silently drop the parametrized cases."""
    assert len(_CLAIMS) >= 4, [c[0] for c in _CLAIMS]


@pytest.mark.skipif(not _CLAIMS, reason="no page claims a verbatim block")
@pytest.mark.parametrize(
    "page,kind,deck,block", _CLAIMS,
    ids=["%s:%s" % (os.path.basename(p), os.path.basename(os.path.dirname(d)))
         for p, _k, d, _b in _CLAIMS])
def test_a_claimed_block_matches_its_shipped_deck(page, kind, deck, block):
    """Every block the manual calls verbatim really is.

    ``deck`` claims byte equality with the whole file; ``excerpt`` claims
    that each quoted line is a line of the file, in file order.  The
    excerpt form is what the terrain and ionosphere sections need: they
    quote the records that define the case and omit the rest.
    """
    path = os.path.join(REPO, deck)
    assert os.path.isfile(path), "%s claims absent deck %s" % (page, deck)
    shipped = _read(path).split("\n")
    if shipped and shipped[-1] == "":
        shipped.pop()
    if kind == "deck":
        assert block == shipped, (
            "%s's block differs from %s at line %d"
            % (os.path.basename(page), deck,
               next((i + 1 for i, (a, b) in enumerate(zip(block, shipped))
                     if a != b), min(len(block), len(shipped)) + 1)))
        return
    at, misses = 0, []
    for quoted in block:
        try:
            at = shipped.index(quoted, at) + 1
        except ValueError:
            misses.append(quoted)
    assert not misses, (
        "%s quotes line(s) that are not in %s in this order (a record "
        "edited without the page, or a reordered excerpt): %s"
        % (os.path.basename(page), deck, misses[:3]))


@pytest.mark.parametrize("page", user_pages(),
                         ids=[os.path.relpath(p, USER) for p in user_pages()])
def test_a_user_page_names_only_paths_that_exist(page):
    """Every skill/examples/<name> token on any user page resolves.  The
    stale ``warmx/examples/Packet1`` route is the defect this pins."""
    text = _read(page)
    named = set(re.findall(r"skill/examples/([A-Za-z0-9_]+)", text))
    missing = sorted(n for n in named
                     if not os.path.isdir(os.path.join(EXAMPLES, n)))
    assert not missing, "%s names absent example(s): %s" % (
        os.path.relpath(page, USER), missing)
    assert "warmx/examples" not in text.replace("skill/examples", ""), (
        "%s still carries the stale ~/warmx/examples route"
        % os.path.relpath(page, USER))


def undefined_substitutions(text, path):
    """The located docutils messages of the substitution references that
    `text` does not define.  The Sphinx roles a user page writes are read as
    literals; a directive docutils does not know is reported and skipped,
    which no substitution message depends on."""
    import io
    from docutils import nodes
    from docutils.core import publish_doctree
    from docutils.parsers.rst import roles

    def _role(name, rawtext, text, lineno, inliner, options={}, content=[]):
        return [nodes.literal(rawtext, text)], []

    for name in ("doc", "ref", "numref", "eq", "term", "abbr", "file",
                 "command", "program", "option", "envvar", "download", "any",
                 "samp", "kbd"):
        roles.register_local_role(name, _role)
    stream = io.StringIO()
    publish_doctree(text, source_path=path, settings_overrides={
        "report_level": 3, "halt_level": 5, "file_insertion_enabled": False,
        "warning_stream": stream})
    return [line for line in stream.getvalue().splitlines()
            if "Undefined substitution referenced" in line]


def test_no_user_page_references_an_undefined_substitution():
    """The documentation build warns on a substitution reference a page does
    not define; the user chapter defines its two (running.rst) and carries
    no other."""
    pytest.importorskip("docutils")
    found = []
    for page in user_pages():
        found += undefined_substitutions(_read(page),
                                         os.path.relpath(page, REPO))
    assert not found, found
    probe = "Title\n=====\n\nthe rate (32/35)*(|w| + c)/dz in plain text\n"
    assert undefined_substitutions(probe, "probe.rst"), \
        "the reader no longer sees an undefined substitution"


def test_the_run_chapter_still_names_an_example():
    """The parametrized check above passes vacuously on a page that names
    no case; running.rst is the page that must name one."""
    assert re.search(r"skill/examples/[A-Za-z0-9_]+", _read(RUNNING)), \
        "running.rst names no example case"


def test_examples_index_lists_every_shipped_case():
    text = _read(EX_INDEX)
    missing = [n for n in shipped_examples() if ("``%s/``" % n) not in text]
    assert not missing, ("examples/index.rst does not list shipped case(s): %s"
                         % missing)


def test_examples_toctree_entries_exist():
    """No entry may point at a page file that is not present (the four
    empty stub pages this chapter used to advertise)."""
    text = _read(EX_INDEX)
    pages = re.findall(r"<([A-Za-z0-9_]+\.rst)>", text)
    assert pages, "examples/index.rst has no toctree entries"
    absent = [p for p in pages
              if not os.path.isfile(os.path.join(USER, "examples", p))]
    assert not absent, "examples/index.rst points at absent page(s): %s" % absent
