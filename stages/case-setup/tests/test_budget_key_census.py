"""The consumer census of the deck key ``i_iono_budget`` (issue #460).

``i_iono_budget`` arms the ion conservation instrument of the forest-resident
ion plasma (``iono_budget.f``).  The instrument is diagnostic only -- the
solution is byte-identical at either value -- and that property rests on the
key having one reader: the instrument's arm, ``ibg_arm`` of ``iono_budget.f``,
which raises the flag ``iq_ibg`` of module ``iono_sequence``; every bracket
point of the ion advance and of the forest ion step asks that flag, never the
key, so no second site can branch the solution on it.  The one other run-time
site is a refusal that stops the run before any frame and branches nothing.

The files whose STATEMENTS name the key, as a whole case-insensitive token,
must therefore be exactly

  * ``set_labels.f``   -- the label (a string literal of the table),
  * ``globals.f``      -- the common block syncHeader generates from the table,
  * ``check_inputs.f`` -- its range and its requirement of the forest under
    the ionosphere (``i_amr = 1`` with ``i_ionosphere >= 1``),
  * ``iono_budget.f``  -- the one reader, ``ibg_arm``,
  * ``amr_iono_fam.f`` -- the arm of the ion group's refusal of the class
    ``k_iono_beg = 2`` (issue #460), where the ion band reaches the domain
    bottom and the transport moves the ion integrals through the open bottom
    face, which the instrument does not capture; it stops the run, world-
    uniformly and before any frame, and branches no solution.
  * ``iono_cf_handoff.f`` -- the capture-slot map of the coarse-fine
    capture registers (``icf_flags_build``, issue #547): under the key every
    local leaf holds a slot, because the instrument reads every leaf's
    captures, while otherwise only the leaves with a coarse-fine role do.
    The map is a storage layout formed at the leaf set's installation, before
    ``ibg_arm`` raises ``iq_ibg``, so it reads the key; the registers' words
    and the solution are the same at either value.

Statements, not comments: fixed-form comment lines and trailing ``!``
comments are dropped before matching, so documentation elsewhere may name the
key while a reader, an assignment or a diagnostic that names it may not.
String literals are kept -- the label itself is one -- so a second site that
prints the key is counted as naming it; a longer name that contains the key
does not count.
"""
import os
import re

import pytest

import src_tree

KEY = "i_iono_budget"
READER = "iono_budget.f"
REFUSAL = "amr_iono_fam.f"
SLOTS = "iono_cf_handoff.f"
EXPECTED = frozenset({"set_labels.f", "globals.f", "check_inputs.f", READER,
                      REFUSAL, SLOTS})

_TOKEN = re.compile(r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])" % KEY,
                    re.IGNORECASE)


def _strip_trailing_comment(line):
    """The line up to a '!' that is outside every string literal."""
    quote = None
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "!":
            return line[:i]
    return line


def statement_text(path):
    """The source text of a fixed-form file with every comment removed:
    column-1 c/C/*/! lines, lines whose first non-blank character is '!',
    and trailing '!' comments outside string literals.  String literals and
    preprocessor lines are kept."""
    out = []
    with open(path, errors="replace") as fh:
        for raw in fh:
            ln = raw.rstrip("\n")
            if ln[:1] in ("c", "C", "*", "!"):
                continue
            if ln.lstrip().startswith("!"):
                continue
            out.append(_strip_trailing_comment(ln))
    return "\n".join(out)


def naming_files(src=None):
    """The base names of the sources under SRC (the checkout's solver tree by
    default) whose statements name the key; src_tree refuses an empty tree."""
    return frozenset(os.path.basename(p)
                     for p in src_tree.sources(root=src)
                     if _TOKEN.search(statement_text(p)))


needs_src = pytest.mark.skipif(not src_tree.present(),
                               reason="no solver source tree")


@needs_src
def test_no_file_outside_the_consumer_set_names_the_key():
    """No second reader: every solver source whose statements name the key
    is one of the six files of the census."""
    got = naming_files()
    extra = sorted(got - EXPECTED)
    assert not extra, (
        "solver sources outside the consumer census name %s in a statement: "
        "%s -- "
        "a bracket point asks the instrument flag iq_ibg of module "
        "iono_sequence; the key is read by check_inputs.f, by ibg_arm in "
        "iono_budget.f, by the class refusal of amr_iono_fam.f "
        "amr_iono_arm() and by the capture-slot map of iono_cf_handoff.f "
        "icf_flags_build() alone (issues #460 and #547)" % (KEY, extra))


@needs_src
def test_the_consumer_set_is_exactly_the_census():
    """The label, its common block, its deck rules, its one reader and the
    arm's class refusal all name the key."""
    got = naming_files()
    assert got == EXPECTED, (
        "the %s consumer census moved: %s (expected %s)"
        % (KEY, sorted(got), sorted(EXPECTED)))


def test_the_scan_counts_statements_and_not_comments(tmp_path):
    """Guard-the-guard on this key: a column-1 comment, an indented '!'
    comment and a trailing '!' comment do not count; a statement, an
    upper-case spelling and a string literal do; a longer name does not; a
    '!' inside a string literal does not start a comment."""
    cases = {
        "c1.f": ("c     i_iono_budget is read by the arm alone\n", False),
        "c2.f": ("      x = 1   ! see i_iono_budget\n", False),
        "c3.f": ("      if( i_iono_budget .eq. 1 ) x = 1\n", True),
        "c4.f": ("      IF( I_IONO_BUDGET .EQ. 1 ) X = 1\n", True),
        "c5.f": ("      lab(i)='i_iono_budget' ; i=i+1\n", True),
        "c6.f": ("      if( i_iono_budget_x .eq. 1 ) x = 1\n", False),
        "c7.f": ("      ! i_iono_budget in an indented comment\n", False),
        "c8.f": ("      print *, 'a ! b', i_iono_budget\n", True),
        "c9.f": ("*     i_iono_budget\n"
                 "      x = 1\n", False),
    }
    for name, (text, _) in cases.items():
        (tmp_path / name).write_text(text)
    got = naming_files(str(tmp_path))
    want = frozenset(n for n, (_, w) in cases.items() if w)
    assert got == want, sorted(got)
