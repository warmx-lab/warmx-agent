"""Every citation of the solver sources must name the rule it stands for.

build_schema.py parses set_labels.f live, but the required/range/combination
logic mirrored from check_inputs.f is hand-encoded, and `build_schema.py
--check` compares the schema against a fresh build of the SAME hand-encoded
tables -- it cannot notice that a citation names something else.  The
citations are scrubbed out of the shipped schema, so they exist purely as the
provenance the next editor of a rule follows.  They are written by name
(`<file>.f <routine>()`, `<file>.f <name> block`, `<file>.f <param> range`),
which does not move with the source lines; a numeric `<file>.f:N-M` pin is
admitted only under skill/ and only with a row in citation_rules.py, and the
tree carries none (issue #917).

scripts/citation_rules.py holds the tables; this module drives them: one arm
per named block (its fragments still in the cited file), the pinned-range arm
for any numeric pin a later change writes, the builder-side gate
(`build_schema.py --check-citations`, which `--check` also runs), the
repository-wide policy arms, the scrubber that keeps every citation form out
of the generated artifacts, and fixture-driven proofs that each failure mode
FAILS (no real source is touched).

Matching is CASE-SENSITIVE: lowercasing the span used to let the English word
"to" satisfy a citation cited for the parameter `To`, a false OK.

The module SKIPS only when no solver source tree exists (a copy of skill/
alone); a cited file is found by its base name through src_tree, so a tree
that lacks it FAILS.
"""
import os
import re

import pytest

import citation_rules
import src_tree
from citation_rules import SOURCE_CITATIONS

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "scripts"))
BUILDER = os.path.join(SCRIPTS, "build_schema.py")
SKILL = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
# The root build_schema reads: WARMX_SRC when set, else this checkout's src/.
SRC = src_tree.env_root()

# Skip only without any source tree; a WARMX_SRC that names no tree fails.
pytestmark = pytest.mark.skipif(
    not (os.environ.get("WARMX_SRC") or src_tree.present()),
    reason="no solver source tree at %s" % SRC)

# One citation site: a solver file, a first range, then any number of chained
# ",N-M" / "/N-M" / "/:N-M" tails.
_R = r"\d+(?:-\d+)?"
_CITE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*\.f):(%s(?:[,/]:?%s)*)"
                   % (_R, _R))
_RANGE = re.compile(r"(\d+)(?:-(\d+))?")

_LINES = {}


def _lines(fname):
    """The cited solver file's lines, read once per file."""
    if fname not in _LINES:
        with open(src_tree.path(fname, SRC)) as f:
            _LINES[fname] = f.readlines()
    return _LINES[fname]


def _span(fname, a, b):
    """The cited range, 1-indexed and inclusive, verbatim (case-sensitive)."""
    return "".join(_lines(fname)[a - 1:b])


def _ranges(src):
    out = []
    for part in re.split(r"[,/]", src.split(":", 1)[1]):
        m = _RANGE.fullmatch(part.lstrip(":"))
        assert m, "unparsable citation %r" % src
        a = int(m.group(1))
        out.append((a, int(m.group(2)) if m.group(2) else a))
    return out


def _expand_table():
    """(id, file, a, b, tokens) for every cited line range in the table."""
    out = []
    for rel, rows in sorted(SOURCE_CITATIONS.items()):
        short = rel.rsplit("/", 1)[-1]
        for idx, (rule, src, tokens) in enumerate(rows):
            fname = src.split(":", 1)[0]
            ranges = _ranges(src)
            per = citation_rules.normalized_tokens(tokens, len(ranges))
            for (a, b), toks in zip(ranges, per):
                out.append(("%s#%d %s [%s:%d-%d]"
                            % (short, idx, rule, fname, a, b),
                            fname, a, b, toks))
    return out


CITED_RULES = _expand_table()


def test_cited_range_contains_its_rule():
    """Every pinned range must contain the tokens that identify its rule (the
    table is empty while no numeric pin is written; the fixture arms below
    prove the check)."""
    bad = []
    for rule, fname, a, b, tokens in CITED_RULES:
        text = _span(fname, a, b)
        missing = [t for t in tokens if t not in text]
        if missing:
            bad.append("%s: %s absent from %s:%d-%d"
                       % (rule, missing, fname, a, b))
    assert not bad, bad


def test_every_cited_range_is_inside_its_file():
    """No pinned range may run past the end of the file it names or invert
    its bounds: the live table, and the gate on a fixture where a range
    past the end and an inverted range both fail it."""
    bad = []
    for rule, fname, a, b, _t in CITED_RULES:
        n = len(_lines(fname))
        if not (1 <= a <= b <= n):
            bad.append((rule, fname, a, b))
    assert not bad, bad


def test_fixture_gate_rejects_a_range_outside_its_file(tmp_path, monkeypatch):
    """foo.f has five lines: a range past its end and an inverted range are
    refused even though no token could be read from them."""
    for sub, src, tok in (("past", "foo.f:4-9", "line5"),
                          ("inverted", "foo.f:3-2", "line3")):
        root = tmp_path / sub
        root.mkdir()
        assert not _fixture(root, monkeypatch, "see %s for the rule\n" % src,
                            {"doc.md": [("the rule", src, [tok])]}), src


def test_every_cited_solver_file_exists():
    """A citation into a file that no longer exists (renamed or merged away
    -- a citation names the base name, wherever under src/ the file lies)
    resolves nowhere."""
    missing = sorted({fname for _id, fname, _a, _b, _t in CITED_RULES
                      if src_tree.find(fname, SRC) is None})
    assert not missing, missing


def test_the_builder_check_citations_gate_is_green():
    """The shipped gate itself: build_schema.py --check-citations re-reads the
    live solver sources, and `--check` runs it too. It also fails when a
    citation site has no table row (or a row no citation), so the population
    can never silently grow unpinned."""
    import build_schema
    assert build_schema.check_citations(verbose=False)


def test_every_citation_in_the_skill_tree_is_pinned():
    """No file ANYWHERE under skill/ may carry a solver-source citation that
    the table does not pin -- the property the issue #221 gate rests on, and
    the property issue #225 widened from check_inputs.f to every cited file.
    The sweep walks the whole tree, so a citation written into a stage that
    had none before is caught the first time the gate runs."""
    import build_schema
    on_disk = build_schema._cited_files()
    assert not (on_disk - set(SOURCE_CITATIONS)), \
        sorted(on_disk - set(SOURCE_CITATIONS))


def _wide_citations():
    """Cited ranges wider than the per-rule width bound."""
    out = set()
    for rows in SOURCE_CITATIONS.values():
        for _rule, src, _tokens in rows:
            for a, b in _ranges(src):
                if b - a + 1 > citation_rules.MAX_RANGE_WIDTH:
                    out.add(src)
    return out


def test_no_cited_range_is_wider_than_the_bound():
    """A citation is provenance for ONE rule, so a very wide range points at a
    region rather than at a check and cannot be falsified by its tokens. Only
    the enumerated envelope blocks, where the rule genuinely is the whole
    block, may exceed the bound."""
    over = sorted(_wide_citations() - citation_rules.WIDE_RANGE_ALLOW)
    assert not over, over


def test_the_wide_range_allowlist_has_no_dead_entries():
    """An allowlist entry left behind after a citation was narrowed would
    silently re-open the width bound for that range."""
    assert citation_rules.WIDE_RANGE_ALLOW == _wide_citations()


# ---------------------------------------------------------------------------
# The lineless `<file>.f <name> block` idiom (issue #225).
# ---------------------------------------------------------------------------
_BLOCKS = [(f, n, t) for f, blocks in
           sorted(citation_rules.NAMED_BLOCK_RULES.items())
           for n, t in sorted(blocks.items())]


@pytest.mark.parametrize("fname,name,tokens", _BLOCKS,
                         ids=["%s %s" % (f, n) for f, n, _t in _BLOCKS])
def test_named_block_still_exists(fname, name, tokens):
    """A named block is cited WITHOUT a line range on purpose -- the region
    moves on every insertion -- so the gate can only existence-check it. Its
    tokens must still be somewhere in the file: a renamed or deleted block
    (a retired parameter, a reworked envelope) fails here."""
    whole = "".join(_lines(fname))
    missing = [t for t in tokens if t not in whole]
    assert not missing, "%s %s block: %s" % (fname, name, missing)


# ---------------------------------------------------------------------------
# The gate's own failure modes, proved on a FIXTURE tree -- no real source or
# skill file is edited by these arms.
# ---------------------------------------------------------------------------
def _fixture(tmp_path, monkeypatch, doc_text, table, blocks=None,
             check_inputs_text="      c dummy\n", nested=False, extra=None):
    """Point build_schema's sweep at a two-file fake tree and run the gate.
    NESTED places the two files in directories of src/, as the solver tree
    lies; EXTRA maps further src-relative paths to their text."""
    import build_schema
    src = tmp_path / "src"
    src.mkdir()
    ci_dir, foo_dir = ((src / "input", src / "neutral" / "dynamics")
                       if nested else (src, src))
    ci_dir.mkdir(parents=True, exist_ok=True)
    foo_dir.mkdir(parents=True, exist_ok=True)
    # check_inputs.f must exist: its absence is the "no source tree" refusal.
    (ci_dir / "check_inputs.f").write_text(check_inputs_text)
    (foo_dir / "foo.f").write_text("      line1\n"
                                   "      the rule token\n"
                                   "      line3\n"
                                   "      an unrelated statement\n"
                                   "      line5\n")
    for rel, text in (extra or {}).items():
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_text(text)
    skill = tmp_path / "skill"
    skill.mkdir()
    (skill / "doc.md").write_text(doc_text)
    monkeypatch.setattr(build_schema, "SRC", str(src))
    monkeypatch.setattr(build_schema, "CHECK_INPUTS",
                        str(ci_dir / "check_inputs.f"))
    monkeypatch.setattr(build_schema, "SKILL_DIR", str(skill))
    # check_citations() also runs the three repository-wide arms (the
    # numeric-pin prohibition, the symbol check and the parameter-range
    # check), which enumerate REPO_DIR: point that at the fixture too, or
    # they would read the real tree against the fixture's src/.
    monkeypatch.setattr(build_schema, "REPO_DIR", str(tmp_path))
    monkeypatch.setattr(citation_rules, "SOURCE_CITATIONS", table)
    monkeypatch.setattr(citation_rules, "NAMED_BLOCK_RULES", blocks or {})
    return build_schema.check_citations(verbose=False)


def test_fixture_gate_accepts_a_citation_on_its_rule(tmp_path, monkeypatch):
    """The control arm: the fixture as built is green, so the failures below
    are caused by the shift and not by the fixture."""
    assert _fixture(tmp_path, monkeypatch, "see foo.f:2 for the rule\n",
                    {"doc.md": [("the rule", "foo.f:2", ["the rule token"])]})


def test_fixture_gate_rejects_a_shifted_range(tmp_path, monkeypatch):
    """Shift the citation (and its table row) by two lines -- exactly what an
    insertion upstream in the solver file does -- and the gate must fail. This
    is the property the whole mechanism exists for."""
    assert not _fixture(tmp_path, monkeypatch, "see foo.f:4 for the rule\n",
                        {"doc.md": [("the rule", "foo.f:4",
                                     ["the rule token"])]})


def test_fixture_gate_rejects_an_unpinned_citation(tmp_path, monkeypatch):
    """A citation with no table row fails, so the population cannot grow
    unpinned."""
    assert not _fixture(tmp_path, monkeypatch,
                        "see foo.f:2 and foo.f:5 for the rules\n",
                        {"doc.md": [("the rule", "foo.f:2",
                                     ["the rule token"])]})


def test_fixture_gate_rejects_a_missing_source_file(tmp_path, monkeypatch):
    """A citation into a file that is not in src/ resolves nowhere."""
    assert not _fixture(tmp_path, monkeypatch, "see gone.f:2 for the rule\n",
                        {"doc.md": [("the rule", "gone.f:2", ["anything"])]})


def test_fixture_gate_finds_a_cited_file_in_a_directory_of_src(tmp_path,
                                                                monkeypatch):
    """The sources lie in directories of src/: a citation names the base
    name, and the gate finds the file wherever it lies, for every form (a
    pinned range, a named block, a routine).  The control arm of the two
    below."""
    assert _fixture(
        tmp_path, monkeypatch,
        "see foo.f:2 for the rule, the foo.f here block and bar.f sub()\n",
        {"doc.md": [("the rule", "foo.f:2", ["the rule token"])]},
        blocks={"foo.f": {"here": ["an unrelated statement"]}},
        nested=True, extra={"output/bar.f": "      subroutine sub\n"
                                            "      end subroutine sub\n"})


def test_fixture_gate_rejects_a_base_name_held_twice(tmp_path, monkeypatch,
                                                     capsys):
    """Two files of one base name in two directories: a citation cannot tell
    them apart, so the gate fails and names both paths."""
    assert not _fixture(
        tmp_path, monkeypatch, "see foo.f:2 for the rule\n",
        {"doc.md": [("the rule", "foo.f:2", ["the rule token"])]},
        nested=True, extra={"output/foo.f": "      the rule token\n"})
    out = capsys.readouterr().out
    assert "more than once" in out, out
    assert os.path.join("output", "foo.f") in out, out
    assert os.path.join("neutral", "dynamics", "foo.f") in out, out


def test_a_refused_tree_gives_a_reader_no_file_to_parse(tmp_path, monkeypatch):
    """A base name held twice makes the locator refuse the tree.  The path
    the builder then hands its readers must name no file: the join of the
    root with the name would be the copy at the top of src/, and a reader
    would parse that copy instead of failing."""
    import build_schema
    src = tmp_path / "src"
    (src / "input").mkdir(parents=True)
    (src / "set_labels.f").write_text("c     the copy at the top\n")
    (src / "input" / "set_labels.f").write_text("c     the copy in its directory\n")
    monkeypatch.setattr(build_schema, "SRC", str(src))
    monkeypatch.setattr(build_schema, "_SOURCE_ERROR", None)
    path = build_schema._source_path("set_labels.f")
    assert build_schema._SOURCE_ERROR is not None
    assert not os.path.exists(path), path
    assert "set_labels.f" in str(build_schema._SOURCE_ERROR)


def test_fixture_gate_rejects_a_file_absent_from_a_nested_tree(tmp_path,
                                                               monkeypatch,
                                                               capsys):
    """A cited base name the nested tree does not hold is reported as not
    existing, by every form."""
    assert not _fixture(
        tmp_path, monkeypatch,
        "see gone.f:2, the gone.f here block and gone.f sub()\n",
        {"doc.md": [("the rule", "gone.f:2", ["anything"])]},
        blocks={"gone.f": {"here": ["anything"]}}, nested=True)
    out = capsys.readouterr().out
    assert out.count("does not exist") == 3, out


def test_fixture_gate_rejects_a_vanished_named_block(tmp_path, monkeypatch):
    """The named-block idiom carries no line range, so the gate checks that
    the block is still THERE; a renamed or deleted block fails."""
    assert not _fixture(
        tmp_path, monkeypatch, "the foo.f gone block was removed\n",
        {"doc.md": [("the rule", "foo.f:2", ["the rule token"])]},
        blocks={"foo.f": {"gone": ["a token no longer in foo.f"]}})


def test_fixture_gate_rejects_an_unpinned_named_block(tmp_path, monkeypatch):
    """A named-block citation whose block has no NAMED_BLOCK_RULES row fails
    the same way an unpinned line citation does."""
    assert not _fixture(
        tmp_path, monkeypatch,
        "see foo.f:2 and the foo.f mystery block\n",
        {"doc.md": [("the rule", "foo.f:2", ["the rule token"])]})


def test_the_real_i_amr_block_rule_is_not_vacuous(tmp_path, monkeypatch,
                                                  capsys):
    """The SHIPPED i_amr token set, run against a check_inputs.f gutted to a
    single i_amr mention, must fail.

    The named-block idiom can only existence-check, so a rule pinned by the
    bare parameter name passes on a block gutted to one line -- a vacuous
    check. This arm drives the real NAMED_BLOCK_RULES entry (the largest, 50
    citing sites) against a fixture source, so weakening those tokens back to
    a bare name fails here."""
    real = citation_rules.NAMED_BLOCK_RULES["check_inputs.f"]["i_amr"]
    gutted = ("      if( i_amr .eq. 1 ) then\n"
              "         amr_max_level = 1\n"
              "      end if\n")
    ok = _fixture(tmp_path, monkeypatch,
                  "provenance: the check_inputs.f i_amr block\n", {},
                  blocks={"check_inputs.f": {"i_amr": list(real)}},
                  check_inputs_text=gutted)
    assert not ok
    assert "i_amr" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# The citation POLICY (issues #233 and #309): a numeric `<file>.f:N[-M]`
# solver pin may appear ONLY under skill/, and the three lineless forms that
# replace it everywhere else each have a checker.
#
# The prohibition arm can only be proved on a fixture: the tracked tree
# carries ZERO numeric pins outside skill/ by construction, which is exactly
# what the checker asserts, so there is no real site to point at.
# ---------------------------------------------------------------------------
def _policy_tree(tmp_path, monkeypatch, files):
    """Point the repository-wide checkers at a fake TRACKED tree.

    The fake src/ carries one routine (really_here) and one live-looking
    parameter token (Nx), so a fixture can name both a resolving and a
    non-resolving symbol or range citation in the same sweep."""
    import build_schema
    src = tmp_path / "src"
    src.mkdir()
    (src / "check_inputs.f").write_text("      c dummy\n")
    (src / "foo.f").write_text("      subroutine really_here( x )\n"
                               "      Nx = 1\n"
                               "      end subroutine really_here\n")
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    monkeypatch.setattr(build_schema, "REPO_DIR", str(tmp_path))
    monkeypatch.setattr(build_schema, "SRC", str(src))
    monkeypatch.setattr(build_schema, "CHECK_INPUTS",
                        str(src / "check_inputs.f"))
    return build_schema


def test_a_numeric_pin_outside_skill_is_reported(tmp_path, monkeypatch):
    """The prohibition itself, with the file and line named -- the acceptance
    criterion of issue #309, whose motivating pin in CLAUDE.md/doc/source had
    already been removed by hand before the gate existed."""
    B = _policy_tree(tmp_path, monkeypatch,
                     {"doc/source/user/x.rst": "prose\nsee foo.f:2 here\n",
                      "CLAUDE.md": "the rule at foo.f:1-3\n"})
    problems, n_scanned, how = B.check_no_line_pins_outside_skill()
    assert how in ("git ls-files -c -o --exclude-standard",
                   "directory walk"), how
    assert n_scanned >= 4, n_scanned
    assert len(problems) == 2, problems
    assert any(p.startswith("doc/source/user/x.rst:2: foo.f:2 ")
               for p in problems), problems
    assert any(p.startswith("CLAUDE.md:1: foo.f:1-3 ") for p in problems), \
        problems
    # the message names the repair, not only the refusal
    assert all("<file>.f <routine>()" in p for p in problems), problems


def test_a_numeric_pin_inside_skill_is_not_reported(tmp_path, monkeypatch):
    """The prohibition is scoped: under skill/ the pin is legal, because the
    table there pins it to its rule's tokens.  Without this arm a checker
    that reported everything would pass the arm above vacuously."""
    B = _policy_tree(tmp_path, monkeypatch,
                     {"skill/stages/x/note.md": "see foo.f:2 here\n"})
    problems, n_scanned, _how = B.check_no_line_pins_outside_skill()
    assert not problems, problems
    assert n_scanned >= 2, n_scanned


def test_a_symbol_citation_naming_no_routine_is_reported(tmp_path,
                                                         monkeypatch):
    """`<file>.f <routine>()` is checked against the file's own declarations,
    with no table: a renamed, moved or deleted routine fails.  That is the
    class no line range can express -- the two amr_driver.f citations of the
    p/T recovery pointed into warmx.f after the block had been lifted out
    into recover_pt.f."""
    B = _policy_tree(tmp_path, monkeypatch,
                     {"doc/x.rst": "foo.f really_here() and foo.f gone_now()\n"
                                   "and gone.f really_here()\n"})
    problems, n_sites = B.check_symbol_citations()
    assert n_sites == 3, n_sites
    assert len(problems) == 2, problems
    assert any("gone_now" in p for p in problems), problems
    assert any("does not exist" in p for p in problems), problems


def test_a_range_citation_naming_a_dead_label_is_reported(tmp_path,
                                                          monkeypatch):
    """`<file>.f <param> range` is checked against the live set_labels.f label
    list and the cited file's own text.  This is the retirement class the
    form has actually suffered: i_slc_amr, i_amr_out and i_iono_zband were
    deleted from the deck while citations of their range checks stayed."""
    B = _policy_tree(tmp_path, monkeypatch,
                     {"doc/x.rst": "foo.f Nx range, foo.f no_such_key range\n"
                                   "and foo.f Nz range\n"})
    problems, n_sites = B.check_range_citations(labels={"Nx", "Nz"})
    assert n_sites == 3, n_sites
    assert len(problems) == 2, problems
    assert any("no_such_key" in p and "set_labels.f" in p
               for p in problems), problems
    # Nz is a live label but foo.f never mentions it
    assert any("no longer mentions" in p and "Nz" in p
               for p in problems), problems


def test_the_repository_wide_checkers_are_not_vacuous():
    """The live tree: every arm must be green AND must have actually looked at
    something.  A coverage check that passes on an empty population is the
    issue #281 review's lesson, so each count is asserted nonzero here."""
    import build_schema
    pin_problems, n_scanned, how = build_schema.check_no_line_pins_outside_skill()
    assert not pin_problems, pin_problems
    assert n_scanned > 100, n_scanned
    # the enumeration mode is reported, so a silent degradation to the
    # git-less fallback is visible in the gate's own output
    assert how == "git ls-files -c -o --exclude-standard", how
    spl_problems, n_splits = build_schema.check_split_citations()
    assert not spl_problems, spl_problems
    assert n_splits >= 20, n_splits
    sym_problems, n_symbols = build_schema.check_symbol_citations()
    assert not sym_problems, sym_problems
    assert n_symbols >= 20, n_symbols
    rng_problems, n_ranges = build_schema.check_range_citations()
    assert not rng_problems, rng_problems
    assert n_ranges >= 30, n_ranges


def test_the_gate_and_the_test_citation_regexes_accept_the_same_sites():
    """The citation grammar is written TWICE on purpose -- _CITE here is an
    independent oracle for build_schema._CITE_SITE -- so a widened grammar
    that is edited in only one of them would silently stop being checked.
    Compared on a corpus of every chained form and its near misses (the tree
    carries no numeric pin, so it cannot exercise the grammar), and over the
    whole tracked tree, not only skill/."""
    import build_schema
    corpus = {"forms.txt": "a foo.f:12 b\nfoo.f:12-34, then\n"
                           "foo.f:12-34,56-78 and foo.f:1/2/3\n"
                           "grid_cartesian.f:1148/:1167/:1181 x\n"
                           "a.f:1-2,3/4-5/:6\n"
                           "foo.f90:12 foo.f: 12 foo.f:x foo.fx:1\n"}
    texts, _how = build_schema._tracked_text()
    found = {}
    for label, pool in (("corpus", corpus), ("tree", texts)):
        mine, theirs = [], []
        for rel in sorted(pool):
            t = pool[rel]
            mine += [(rel, t.count("\n", 0, m.start()) + 1, m.group(0))
                     for m in _CITE.finditer(t)]
            theirs += [(rel, t.count("\n", 0, m.start()) + 1, m.group(0))
                       for m in build_schema._CITE_SITE.finditer(t)]
        assert mine == theirs, (label, sorted(set(mine) ^ set(theirs)))
        found[label] = [x[2] for x in mine]
    assert found["corpus"] == [
        "foo.f:12", "foo.f:12-34", "foo.f:12-34,56-78", "foo.f:1/2/3",
        "grid_cartesian.f:1148/:1167/:1181", "a.f:1-2,3/4-5/:6"], \
        found["corpus"]


def test_the_block_name_class_refuses_prose():
    """_BLOCK_SITE's name group was `(\\S+)` while the sweep ran under skill/
    only.  Repository-wide it reads ordinary solver prose as a citation --
    the measured instance is recover_pt.f, 'the block lifted out of
    warmx.f (the block formerly inlined ...', which matched with the block
    name '(the'.  The tightened class still accepts every real block name,
    including the forms that are not bare identifiers (a comparison, a
    hyphen)."""
    import build_schema
    accept = ["warmx.f state_update block",
              "check_inputs.f iubc_z1==11 block",
              "rhs_fluxes.f char-BC block", "check_inputs.f slice blocks"]
    for s in accept:
        assert build_schema._BLOCK_SITE.search(s), s
    for s in ["warmx.f (the block formerly inlined here",
              "warmx.f 'quoted' block"]:
        assert not build_schema._BLOCK_SITE.search(s), s


def test_every_named_block_row_is_reachable_from_a_real_citation():
    """NAMED_BLOCK_RULES carries several source files, not one: the
    check_inputs.f deck rules, the box rules of grid_cartesian.f, the
    step-loop and stage regions of warmx.f and step_sequence.f, the
    rhs_fluxes.f regions, the input_processing.f params.out writer and
    others.  Some rows are cited only from src/ comments, so
    check_citations() reports a dead row correctly only when the sweep that
    feeds it covers src/ as well as skill/ -- this arm pins that the src
    sweep is non-empty and names both files."""
    import build_schema
    sites = build_schema._src_block_sites()
    assert len(sites) >= 15, sites
    cited = {(f, n) for _rel, _ln, f, n in sites}
    assert ("step_sequence.f", "state_update") in cited, sorted(cited)
    assert ("rhs_fluxes.f", "rhs3_energy_row") in cited, sorted(cited)
    assert set(citation_rules.NAMED_BLOCK_RULES) >= {
        "check_inputs.f", "grid_cartesian.f", "input_processing.f",
        "rhs_fluxes.f", "warmx.f"}


def test_the_declaration_rule_is_neither_loose_nor_tight():
    """The symbol check's whole soundness is citation_rules.declares().  Too
    tight and a typed or recursive declaration reads as missing (a false
    failure the next editor would 'fix' by deleting the citation); too loose
    and a comment naming the routine, or a call to it, satisfies the check --
    which would make the whole form vacuous."""
    cases = [("      subroutine foo( x )\n", "foo", True),
             ("      real function bar(x)\n", "bar", True),
             ("      integer(8) function baz( )\n", "baz", True),
             ("      recursive subroutine qux( a )\n", "qux", True),
             ("      RECURSIVE SUBROUTINE QUX2( A )\n", "QUX2", True),
             ("      module solution\n", "solution", True),
             ("      program warmx\n", "warmx", True),
             ("      entry zap( a )\n", "zap", True),
             ("      end subroutine foo\n", "foo", True),
             # a declaration below a comment line of the same file
             ("c     the routine\n      subroutine below( x )\n", "below", True),
             # a fixed-form comment line (column 1 c, C, * or !) that merely
             # NAMES the routine is not a declaration
             ("c     the subroutine ghost does stuff\n", "ghost", False),
             ("C     subroutine big_ghost( )\n", "big_ghost", False),
             ("*     subroutine star_ghost( )\n", "star_ghost", False),
             ("!     subroutine bang_ghost( )\n", "bang_ghost", False),
             # nor is a call site, nor a longer name with the same prefix
             ("      call foo( x )\n", "foo", False),
             ("      subroutine foobar( x )\n", "foo", False)]
    bad = [(t.strip(), n, want) for t, n, want in cases
           if citation_rules.declares(t, n) != want]
    assert not bad, bad
    assert all(citation_rules.declares(t, n) ==
               bool(re.search(citation_rules.DECL_RE % re.escape(n), t))
               for t, n, _ in cases)


def test_the_symbol_check_reads_declarations_through_the_shared_rule(
        tmp_path, monkeypatch):
    """build_schema.py holds no declaration pattern of its own: the symbol
    check asks citation_rules.declares(), the rule the routine evidence of a
    manuscript ledger also reads, so the two cannot disagree on what a
    declaration is."""
    B = _policy_tree(tmp_path, monkeypatch,
                     {"doc/x.rst": "foo.f really_here()\n"})
    assert not hasattr(B, "_DECL_RE")
    asked = []

    def refuse(text, ident):
        asked.append(ident)
        return False

    monkeypatch.setattr(citation_rules, "declares", refuse)
    problems, n_sites = B.check_symbol_citations()
    assert n_sites == 1 and asked == ["really_here"], (n_sites, asked)
    assert len(problems) == 1 and "declares no subroutine" in problems[0], problems


def test_a_range_citation_shadowed_by_a_longer_label_is_reported(tmp_path,
                                                                 monkeypatch):
    """The parameter-range check tests a TOKEN, not a substring.  Where one
    live label is a prefix of another -- i_amr against i_amr_budget,
    i_amr_subcycle, i_amr_spinup, all live -- a containment test is vacuous:
    the citation would stay green after the i_amr rule had been deleted from
    check_inputs.f, as long as any longer label survived.  That is exactly
    the retirement class this form exists to catch."""
    B = _policy_tree(tmp_path, monkeypatch,
                     {"doc/x.rst": "foo.f i_amr range\n"})
    (tmp_path / "src" / "foo.f").write_text(
        "      subroutine really_here( x )\n"
        "      if( i_amr_budget .eq. 1 ) Nx = 1\n"
        "      end subroutine really_here\n")
    problems, n_sites = B.check_range_citations(labels={"Nx", "i_amr",
                                                        "i_amr_budget"})
    assert n_sites == 1, n_sites
    assert len(problems) == 1, problems
    assert "no longer mentions" in problems[0] and "i_amr" in problems[0]


def test_a_range_citation_whose_own_token_survives_is_accepted(tmp_path,
                                                               monkeypatch):
    """The positive control for the arm above: the word-boundary match must
    still accept the label where it really is present."""
    B = _policy_tree(tmp_path, monkeypatch,
                     {"doc/x.rst": "foo.f i_amr range\n"})
    (tmp_path / "src" / "foo.f").write_text(
        "      subroutine really_here( x )\n"
        "      if( i_amr .eq. 1 .and. i_amr_budget .eq. 1 ) Nx = 1\n"
        "      end subroutine really_here\n")
    problems, n_sites = B.check_range_citations(labels={"Nx", "i_amr",
                                                        "i_amr_budget"})
    assert n_sites == 1 and not problems, problems


# ---------------------------------------------------------------------------
# The ONE-LINE rule (issue #309): a citation split across a line break is
# invisible to every other checker, so it is the one way a citation can be
# both wrong and green -- the measured instance named a warmx.f "history
# block" that has no registry row (the region is registered as iono_hist).
# ---------------------------------------------------------------------------
def test_a_citation_split_across_a_line_break_is_reported(tmp_path,
                                                          monkeypatch):
    """All four tails, each behind a different comment prefix: a Fortran
    comment, a deck '#' comment, and no prefix at all."""
    B = _policy_tree(tmp_path, monkeypatch, {
        "src/a.f": "c   the region described in the warmx.f\n"
                   "c   iono_hist block whenever i_ionosphere >= 1\n",
        "deck/warmx.inp": "#   the class admitted by the check_inputs.f\n"
                          "#   iono block, see the manual\n",
        "doc/x.rst": "the recovery in recover_pt.f\n"
                     "recover_pt() is where it went\n",
        "doc/y.rst": "the rule at check_inputs.f\n"
                     ":2950-2957 refuses it\n",
        "doc/z.rst": "the range check in check_inputs.f\n"
                     "vis_cap_nu range is unconditional\n",
    })
    problems, n_pairs = B.check_split_citations()
    assert n_pairs >= 5, n_pairs
    assert len(problems) == 5, problems
    for want in ("iono_hist block", "iono block", "recover_pt()",
                 ":2950-2957", "vis_cap_nu range"):
        assert any(want in p for p in problems), (want, problems)
    # the message names the repair
    assert all("ONE line" in p for p in problems), problems


def test_ordinary_prose_ending_in_a_source_name_is_not_reported(tmp_path,
                                                                monkeypatch):
    """The arm above must not be satisfied by any line ending in '<x>.f':
    the tail has to LOOK like a citation, or the checker would report the
    solver comments wholesale."""
    B = _policy_tree(tmp_path, monkeypatch, {
        "doc/x.rst": "the loop lives in warmx.f\n"
                     "and the filter runs after it\n",
        "src/b.f": "c   see warmx.f\n"
                   "c   for the step sequence\n",
        "doc/y.rst": "the driver is warmx.f\n\n"
                     "A new paragraph starts here\n",
    })
    problems, n_pairs = B.check_split_citations()
    assert n_pairs >= 3, n_pairs
    assert not problems, problems


def test_a_split_behind_a_banner_comment_prefix_is_reported(tmp_path,
                                                            monkeypatch):
    """The solver's banner comments open every line with a comment marker
    AND a run of asterisks ("c   *** ", "c      *** "), so the tail sits
    behind two prefixes.  The checker read only the first, and 25 such
    splits in 14 solver files went unseen until the follow-up of issue
    #458; each of the three lineless tails must be found behind it."""
    B = _policy_tree(tmp_path, monkeypatch, {
        "src/a.f": "c   *** the stage body the two drivers share, step_sequence.f\n"
                   "c   *** step_substage(), advances the state\n",
        "src/b.f": "c      *** the run-end census (the warmx.f\n"
                   "c      *** summary block's mirror) closes the run\n",
        "src/c.f": "c            *** the check in check_inputs.f\n"
                   "c            *** vis_cap_nu range is unconditional\n",
    })
    problems, n_pairs = B.check_split_citations()
    assert n_pairs == 3, n_pairs
    assert len(problems) == 3, problems
    for want in ("step_sequence.f step_substage()",
                 "warmx.f summary block", "check_inputs.f vis_cap_nu range"):
        assert any(want in p for p in problems), (want, problems)


def test_the_joined_banner_citation_is_not_reported(tmp_path, monkeypatch):
    """The positive control for the arm above: the same three citations
    joined onto one banner line each, and a banner line ending in a file
    name whose next line is ordinary prose, are all accepted."""
    B = _policy_tree(tmp_path, monkeypatch, {
        "src/a.f": "c   *** the stage body the two drivers share,\n"
                   "c   *** step_sequence.f step_substage(), advances it\n",
        "src/b.f": "c      *** the run-end census (the\n"
                   "c      *** warmx.f summary block's mirror) closes the run\n",
        "src/c.f": "c            *** the check in\n"
                   "c            *** check_inputs.f vis_cap_nu range is set\n",
        "src/d.f": "c   *** the loop lives in warmx.f\n"
                   "c   *** and the filter runs after it\n",
    })
    problems, n_pairs = B.check_split_citations()
    assert n_pairs == 1, n_pairs
    assert not problems, problems


def test_the_live_tree_carries_no_split_citation():
    """The whole tracked tree, green: the two measured sites (the
    ionospheric_dynamics.f iono_hist comment and the reflect_gate vehicle
    deck's check_inputs.f iono note) were joined when this arm landed."""
    import build_schema
    problems, n_pairs = build_schema.check_split_citations()
    assert not problems, problems
    assert n_pairs >= 20, n_pairs


# ---------------------------------------------------------------------------
# The git-less fallback enumeration (issue #309 review).
# ---------------------------------------------------------------------------
def _no_git(monkeypatch, B):
    def boom(*_a, **_k):
        raise OSError("no git here")
    monkeypatch.setattr(B.subprocess, "check_output", boom)


def test_the_fallback_walk_stops_at_a_nested_checkout(tmp_path, monkeypatch):
    """Without git the sweep walks the directory tree, which cannot read
    .gitignore.  It must at least stop where the repository does: a nested
    checkout or worktree (a directory holding its own '.git') is another
    repository's content, and the agent-worktree root '.claude' holds whole
    re-rooted copies of THIS one -- whose skill/ trees lose the skill/-prefix
    exemption and would report as thousands of violations.  Measured on the
    live tree before the fix: 1911 problems."""
    B = _policy_tree(tmp_path, monkeypatch, {
        "doc/ok.rst": "no pin here\n",
        "nested/.git": "gitdir: elsewhere\n",
        "nested/doc/x.rst": "see foo.f:2 here\n",
        "nested/skill/note.md": "see foo.f:2 here\n",
        ".claude/worktrees/agent-1/doc/x.rst": "see foo.f:1-3 here\n",
        ".claude/worktrees/agent-1/skill/note.md": "see foo.f:2 here\n",
    })
    _no_git(monkeypatch, B)
    B._TRACKED_CACHE.clear()
    try:
        rels, untracked, how = B._tracked_files()
        assert how == "directory walk", how
        assert untracked == [], untracked
        assert not [r for r in rels if r.startswith("nested/")], rels
        assert not [r for r in rels if r.startswith(".claude/")], rels
        problems, _n, how = B.check_no_line_pins_outside_skill()
        assert not problems, problems
        assert how == "directory walk", how
    finally:
        B._TRACKED_CACHE.clear()


def test_the_fallback_still_reports_a_real_pin(tmp_path, monkeypatch):
    """The positive control: the two exclusions above must not make the
    fallback blind to a pin in the checkout's own tracked content."""
    B = _policy_tree(tmp_path, monkeypatch, {
        "nested/.git": "gitdir: elsewhere\n",
        "nested/doc/x.rst": "see foo.f:2 here\n",
        "doc/real.rst": "see foo.f:2 here\n",
    })
    _no_git(monkeypatch, B)
    B._TRACKED_CACHE.clear()
    try:
        problems, _n, _how = B.check_no_line_pins_outside_skill()
        assert len(problems) == 1, problems
        assert problems[0].startswith("doc/real.rst:1: foo.f:2 "), problems
    finally:
        B._TRACKED_CACHE.clear()


# ---------------------------------------------------------------------------
# The live gate on the real tree: every citation form is found and resolves.
#
# The totals are deliberately NOT pinned: a count that moves with every text
# edit of a landing guards nothing the resolve gate above does not already
# catch (a stale, split, unpinned or unresolvable citation fails it by name).
# What a total did guard -- a scan that silently finds nothing -- is held by a
# non-vacuity bound per citation class instead.
# ---------------------------------------------------------------------------
def test_the_live_gate_passes_and_finds_every_citation_class(capsys):
    """`build_schema.check_citations` passes on the tree, and each class the
    tree carries (named-block sites, symbol sites, parameter-range sites,
    tracked files outside skill/) counts at least one, so a sweep that stops
    matching cannot pass on an empty population.  The line-range class is
    empty by design (no numeric pin is written, issue #917): it must count
    exactly the rows citation_rules.SOURCE_CITATIONS pins, so a pin written
    without its row, or a row whose pin was converted, fails here and in the
    gate."""
    import build_schema
    assert build_schema.check_citations(verbose=True)
    out = capsys.readouterr().out
    m = re.search(r"OK: (\d+) citation site\(s\) / (\d+) line range\(s\).*?"
                  r"plus (\d+) named-block citation\(s\)", out, re.S)
    assert m, out
    got = {"line_range_sites": int(m.group(1)),
           "line_ranges": int(m.group(2)),
           "named_block_sites": int(m.group(3))}
    m = re.search(r"OK: (\d+) symbol citation\(s\) and (\d+) parameter-range "
                  r"citation\(s\) resolve; no numeric solver pin in the "
                  r"(\d+) tracked file\(s\)", out, re.S)
    assert m, out
    got["symbol_sites"] = int(m.group(1))
    got["range_sites"] = int(m.group(2))
    got["tracked_outside_skill"] = int(m.group(3))
    got["named_block_files"] = len(citation_rules.NAMED_BLOCK_RULES)
    got["named_block_names"] = sum(len(v) for v
                                   in citation_rules.NAMED_BLOCK_RULES.values())
    rows = sum(len(v) for v in SOURCE_CITATIONS.values())
    assert got.pop("line_range_sites") == rows, (got, rows)
    assert got.pop("line_ranges") >= rows, (got, rows)
    empty = sorted(k for k, v in got.items() if v < 1)
    assert not empty, "citation class(es) found nothing: %s (%s)" % (empty, got)


# ---------------------------------------------------------------------------
# The scrubber: no citation form reaches a generated artifact (issue #917).
# The numeric pins it was written for left whole; a lineless citation inside
# an evidence bracket or as a whole parenthesis used to leave its name
# behind ('[C1 i_amr block]', '( dep_tl)').
# ---------------------------------------------------------------------------
def test_the_scrubber_removes_every_citation_form_whole():
    """Each form, inside an evidence bracket and as a whole parenthesis,
    leaves nothing of itself; in running prose a routine keeps its name (its
    file token and empty parentheses go, as before)."""
    import build_schema
    S = build_schema._strip_src
    cases = [
        ("[C1 check_inputs.f:12-34] must be 1", "[C1] must be 1"),
        ("[C1 check_inputs.f i_spline range] must be 1", "[C1] must be 1"),
        ("[C1 check_inputs.f i_amr block] the NOTE", "[C1] the NOTE"),
        ("[C1 check_inputs.f i_dm_avg blocks] modes", "[C1] modes"),
        ("[C1 set_atmos.f set_atmos(), init.f restart_ext block] "
         "1 => read", "[C1] 1 => read"),
        ("[C1 check_inputs.f iono block; issue #186] taper",
         "[C1 issue #186] taper"),
        ("[C2 check_inputs.f iubc_z1==11 block] x", "[C2] x"),
        ("required_if i_cfl == 0  (check_inputs.f dt0 block)",
         "required_if i_cfl == 0"),
        ("the height (amr_regen.f regen_background_at()), not the row",
         "the height, not the row"),
        ("the time levels lie above the deck alone (amr_tl.f dep_tl()): every",
         "the time levels lie above the deck alone: every"),
        ("the one predicate neutral_ic_formers.f nic_native_why() serves it",
         "the one predicate nic_native_why serves it"),
    ]
    bad = [(src, S(src), want) for src, want in cases if S(src) != want]
    assert not bad, bad


def test_the_generated_schema_carries_no_citation_residue():
    """The tracked schema (regenerated with the scrubber above) holds no
    source file name, no named tail left in an evidence bracket and no
    parenthesis left holding a bare routine name."""
    import json
    with open(os.path.join(HERE, "..", "warmx_inp_schema.json")) as f:
        doc = json.load(f)

    def strings(o):
        if isinstance(o, dict):
            for v in o.values():
                yield from strings(v)
        elif isinstance(o, list):
            for v in o:
                yield from strings(v)
        elif isinstance(o, str):
            yield o

    pats = [re.compile(r"\b[A-Za-z_]\w*\.f\b"),
            re.compile(r"\[C[12][^]]*\b(?:blocks?|ranges?)\]"),
            re.compile(r"\(\s+[A-Za-z_]\w*\)")]
    hits = [m.group(0) for s in strings(doc) for p in pats
            for m in p.finditer(s)]
    assert not hits, hits


def test_no_untracked_text_file_outside_skill():
    """An untracked, non-ignored text file outside skill/ (a run tree left in
    the checkout without an ignore rule) is refused by name: the prohibition
    sweep reads it but no commit carries it.  Stage it (git add), ignore it
    (.gitignore) or remove it."""
    import build_schema
    stray = [r for r in build_schema.untracked_text_paths()
             if not r.startswith("skill/")]
    assert not stray, ("untracked, non-ignored text file(s) outside skill/: "
                       "stage, ignore or remove them: %s" % stray)
