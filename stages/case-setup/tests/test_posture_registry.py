"""The posture registry against its certifying record and every marked copy
(issue #310).

`case_model.yaml` IS the registry: it is machine-readable, schema-validated by
`model_io.validate_model`, consumed by gen_deck / spec_check / deck_check, and
mirrored to `case_model.json`. What it lacked was a link to the artifact a
RE-CERTIFICATION edits first -- the measurement record -- and to the prose copies
that restate its numbers. A re-measurement that updated the record but not the
registry would have shipped a superseded value into every posture-generated deck,
and nothing would have failed.

So every posture now declares `certifying_record: {file, section}`, and a region
of that record (or of any copy) may be CLAIMED for a posture with a one-line
comment marker, in the shape of the `.. Verbatim ... from <path>` precedent this
suite already uses for shipped-deck excerpts:

    rst:  .. posture: <kind> <name>[ except <key>=<value> ...]
          .. posture: end                      (kind `prose` only)
    md:   <!-- posture: <kind> <name>[ except ...] -->
          <!-- posture: end -->

The single-colon comment form is deliberate: `.. posture:: name` would be an
UNKNOWN SPHINX DIRECTIVE and would break the repository's zero-warning build,
while `.. posture: ...` parses as a plain docutils comment and renders nothing.

Three kinds:
  certifies  the record's own statement. The region must be a RECORD BLOCK whose
             key set EQUALS the posture's fix set, there is exactly ONE such
             claim per posture in the whole tree, and it must live in the file
             the registry's `certifying_record` names.
  records    a copy in record-block form: key set a SUBSET, every value matching.
  prose      a narrative copy delimited by an explicit `end` marker: every
             (posture-key, value) pair the region states must match, unless the
             pair is listed in the marker's own `except` clause -- which puts the
             reason where a reader of the page sees it.

The claim is OPT-IN because the manuals deliberately state values that are NOT
the posture's, and a blind sweep would have to carry exceptions for all of them.
LEFT UNMARKED ON PURPOSE, and out of scope for this gate:
  * the historical records the manuals keep of the retired lagged-Hall Picard
    outer and of the postures that configured it (issue #386): they state
    values of keys that are no longer labels, so no posture value is being
    copied there.
  * the refusal statement (``i_iono_floor_lock=0``) in
    doc/source/user/ionosphere.rst and doc/source/user/input.rst.
  * the ENVELOPE-LEGALITY sentences of the AMR pages -- what
    ``check_inputs`` admits under ``i_amr=1``, e.g. doc/source/user/amr.rst's
    ``i_dycore`` requirement, theory/amr.rst's
    *Scope and regime* and the Patch AMR topic
    skill/warmx/reference/arch-forest/patch-amr.md.  They state the
    admitted SET, not a certified configuration,
    so no posture value is being copied there.  The AMR pages' value-bearing
    regions -- the *Two-way.* paragraph of theory/amr.rst, the coupling bullet
    list of user/amr.rst and the two-way recipe fence of
    skill/examples/IonoAMR/README.md -- ARE claimed on the existing postures,
    without an ``except`` clause: the forest hosts exactly one IMEX
    arrangement, so the AMR-hosted two-way class IS the certified envelope,
    and the core-independent half of it is the ``iono_two_way_safeguards``
    posture.
  * doc/source/user/ionosphere.rst and doc/source/user/configuring.rst verbatim
    deck excerpts, already pinned line-for-line to the shipped deck by
    test_manual_docs.py.

Beyond the prose, the one MACHINE copy of posture values left is compared to
the registry here too: build_schema's AUTHOR_DEFAULTS table.  The validator
advisory and the two solver diagnostic strings that also carried posture values
named the composite-mesh recovery posture, and went with it at issue #386.

TWO HAZARDS WHEN AUTHORING A MARKER, both found the hard way:

  * RECORD-BLOCK MARKERS DO NOT STACK.  `_record_block` takes the block that
    FOLLOWS the marker, and a second `certifies`/`records` marker is not a
    block, so the first of two adjacent record-block markers returns an EMPTY
    region.  Two record blocks therefore need prose (or any non-marker content)
    between them -- which is how the certified two-way envelope is written in
    its record: a five-record `certifies iono_two_way_envelope` block, a
    sentence, then a two-record `certifies iono_two_way_safeguards` block.
    Only `prose` markers stack, because they share the one `end`.
  * `except` APPLIES TO EVERY KIND, not only to `prose`.  The clause is parsed
    by `_parse_marker` and consumed by the value comparison, both of which run
    over all three kinds, so a `records` block may carry one too -- the
    documentation calls it a prose idiom only because that is where the
    deliberately different values are written.  A stale clause fails
    `test_no_except_clause_is_stale` whatever kind carries it.
"""
import os
import re

import pytest

import model_io
import build_schema as B
import validate_deck as vd

HERE = os.path.dirname(os.path.abspath(__file__))
CASE_DIR = os.path.normpath(os.path.join(HERE, ".."))
REPO = os.path.normpath(os.path.join(CASE_DIR, "..", "..", ".."))

KINDS = ("certifies", "records", "prose")

# Roots swept for markers. Anything outside them is not scanned, so a claim
# written elsewhere is simply not honoured.
ROOTS = ("doc/source", "skill")
FILES = ("CLAUDE.md", "README.md", "AGENTS.md")
SUFFIXES = (".rst", ".md")

RST_MARK = re.compile(r'^\s*\.\.\s+posture:\s*(.+?)\s*$')
MD_MARK = re.compile(r'^\s*<!--\s*posture:\s*(.+?)\s*-->\s*$')
# `x` (md code span) and ``x`` (rst inline literal) -> their content
CODE_SPAN = re.compile(r'``([^`]+)``|`([^`]+)`')


def _iter_files():
    seen = []
    for root in ROOTS:
        base = os.path.join(REPO, root)
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in (".git", "_build",
                                                            "__pycache__")]
            for fn in sorted(filenames):
                if fn.endswith(SUFFIXES):
                    seen.append(os.path.join(dirpath, fn))
    for fn in FILES:
        p = os.path.join(REPO, fn)
        if os.path.isfile(p):
            seen.append(p)
    return seen


def _parse_marker(text):
    """'<kind> <name>[ except k=v k=v]' -> (kind, name, {k: v}) or ('end',...)."""
    if text.strip() == "end":
        return ("end", None, {})
    parts = text.split()
    kind, name, exc = parts[0], (parts[1] if len(parts) > 1 else None), {}
    if len(parts) > 2:
        assert parts[2] == "except", text
        for tok in parts[3:]:
            k, _sep, v = tok.partition("=")
            exc[k] = v
    return (kind, name, exc)


def _record_block(lines, i):
    """The record block following marker line i, as a list of lines.

    rst: skip a `.. code-block:: none` (with its option lines) or a line ending
    in '::', then the blank, then the contiguous INDENTED run.
    md:  the next fenced block.
    Returns [] when no block follows (which the caller reports as a failure)."""
    j = i + 1
    n = len(lines)
    while j < n and not lines[j].strip():
        j += 1
    if j >= n:
        return []
    if lines[j].lstrip().startswith("```"):
        fence = lines[j].strip()[:3]
        j += 1
        out = []
        while j < n and not lines[j].strip().startswith(fence):
            out.append(lines[j])
            j += 1
        return out
    if lines[j].lstrip().startswith(".. code-block::") or \
            lines[j].rstrip().endswith("::"):
        j += 1
        while j < n and re.match(r'^\s+:\w[\w-]*:', lines[j]):
            j += 1
        while j < n and not lines[j].strip():
            j += 1
    out = []
    while j < n and (not lines[j].strip() or lines[j][:1] in (" ", "\t")):
        if lines[j].strip():
            out.append(lines[j])
        elif out:
            break
        j += 1
    return out


def _prose_block(lines, i, is_md):
    """Marker line i up to (not including) the matching `end` marker."""
    pat = MD_MARK if is_md else RST_MARK
    out = []
    for j in range(i + 1, len(lines)):
        m = pat.match(lines[j])
        if m and _parse_marker(m.group(1))[0] == "end":
            return out, True
        out.append(lines[j])
    return out, False


def _claims():
    """[(path, kind, name, except, region_lines, is_record_block)] over the tree."""
    out = []
    for path in _iter_files():
        is_md = path.endswith(".md")
        pat = MD_MARK if is_md else RST_MARK
        lines = open(path, encoding="utf-8").read().split("\n")
        for i, line in enumerate(lines):
            m = pat.match(line)
            if not m:
                continue
            kind, name, exc = _parse_marker(m.group(1))
            if kind == "end":
                continue
            assert kind in KINDS, "%s:%d: unknown posture marker kind %r" % (
                os.path.relpath(path, REPO), i + 1, kind)
            if kind == "prose":
                region, closed = _prose_block(lines, i, is_md)
                assert closed, "%s:%d: `prose` claim has no `posture: end`" % (
                    os.path.relpath(path, REPO), i + 1)
                out.append((path, kind, name, exc, region, False))
            else:
                region = _record_block(lines, i)
                out.append((path, kind, name, exc, region, True))
    return out


CLAIMS = _claims()


def _pairs(region, keys):
    """[(key, value_token)] the region states, for the posture's own keys.

    Code spans are stripped to their content first, so ``i_dycore=1`` and a plain
    i_dycore 1 read alike. INEQUALITIES do not match (the value group requires a
    digit right after the separator), so `theta_imp >= 0.8` and the like are
    correctly ignored rather than mis-read."""
    text = "\n".join(region)
    text = CODE_SPAN.sub(lambda m: m.group(1) or m.group(2), text)
    out = []
    for k in keys:
        for m in re.finditer(r'(?<![A-Za-z0-9_])(%s)\s*(?:=|\s)\s*([-+]?\d[\w.+\-]*)'
                             % re.escape(k), text):
            out.append((k, m.group(2).rstrip(".,;:")))
    return out


def _is_record_line(line):
    return bool(re.match(r'^\s*[A-Za-z_]\w*\s+\S+\s*(#.*)?$', line))


# --------------------------------------------------------------------------
# structure
# --------------------------------------------------------------------------
def test_every_claim_names_a_registered_posture():
    known = set(model_io.postures())
    bad = [(os.path.relpath(p, REPO), n) for p, _k, n, _e, _r, _b in CLAIMS
           if n not in known]
    assert not bad, bad


def test_every_posture_has_exactly_one_certifies_claim_in_its_own_record():
    reg = model_io.postures()
    cert = {}
    for path, kind, name, _e, _r, _b in CLAIMS:
        if kind == "certifies":
            cert.setdefault(name, []).append(os.path.relpath(path, REPO))
    for name, rec in reg.items():
        assert name in cert, "%s has no `certifies` claim" % name
        assert len(cert[name]) == 1, (name, cert[name])
        assert cert[name][0].replace(os.sep, "/") == rec["certifying_record"]["file"], \
            (name, cert[name], rec["certifying_record"]["file"])


_BLOCK_CLAIMS = [(i, c) for i, c in enumerate(CLAIMS) if c[1] != "prose"]


@pytest.mark.parametrize(
    "idx", [i for i, _c in _BLOCK_CLAIMS],
    ids=["%d:%s:%s" % (i, c[2], os.path.relpath(c[0], REPO).replace(os.sep, "/"))
         for i, c in _BLOCK_CLAIMS])
def test_a_record_block_claim_is_a_record_block(idx):
    """A `certifies`/`records` region must stay in `key value` record form, so a
    block cannot silently become prose and stop being comparable.

    The row carries the claim's INDEX, not its (path, kind, name) triple: two
    claims of the same triple in one file would otherwise both validate the
    first region and leave the second -- including the emptiness assertion, the
    only defence against a marker followed by a non-record block -- unchecked."""
    path, kind, name, _exc, region, _b = CLAIMS[idx]
    rel = os.path.relpath(path, REPO)
    assert region, "%s: %s claim for %s has no record block" % (rel, kind, name)
    bad = [ln for ln in region if not _is_record_line(ln)]
    assert not bad, (rel, name, bad)


def test_a_certifies_region_states_the_whole_fix_set():
    for path, kind, name, _e, region, _b in CLAIMS:
        if kind != "certifies":
            continue
        want = set(model_io.posture_fix_set(name))
        got = set(k for k, _v in _pairs(region, want))
        assert got == want, (os.path.relpath(path, REPO), name,
                             sorted(want - got), sorted(got - want))


def test_a_records_region_states_a_subset_of_the_fix_set():
    for path, kind, name, _e, region, _b in CLAIMS:
        if kind != "records":
            continue
        want = set(model_io.posture_fix_set(name))
        got = set(k for k, _v in _pairs(region, want))
        assert got and got <= want, (os.path.relpath(path, REPO), name, sorted(got))


# --------------------------------------------------------------------------
# the values themselves
# --------------------------------------------------------------------------
def test_every_claimed_value_matches_the_registry():
    """The point of the whole gate: a value a claimed region states must equal
    the value the registry fixes, compared through the deck grammar (1.0e-6 ==
    1e-06 == 1.0d-6)."""
    bad = []
    for path, _kind, name, exc, region, _b in CLAIMS:
        fixes = model_io.posture_fix_set(name)
        for k, v in _pairs(region, set(fixes)):
            if k in exc and model_io._same_value(exc[k], v):
                continue                       # a documented, in-page exception
            if not model_io._same_value(v, fixes[k]):
                bad.append((os.path.relpath(path, REPO), name, k, v, fixes[k]))
    assert not bad, bad


def test_no_except_clause_is_stale():
    """An `except` pair that the region no longer states is a stale exemption:
    it would silently keep a future drift out of the comparison."""
    stale = []
    for path, _kind, name, exc, region, _b in CLAIMS:
        if not exc:
            continue
        stated = _pairs(region, set(exc))
        for k, v in exc.items():
            if not any(kk == k and model_io._same_value(vv, v) for kk, vv in stated):
                stale.append((os.path.relpath(path, REPO), name, k, v))
    assert not stale, stale


# --------------------------------------------------------------------------
# anti-vacuity: the sweep must find the corpus it claims to police
# --------------------------------------------------------------------------
# The gate holds WHAT a claim states, never HOW MANY copies exist or WHICH file
# carries them: a marked copy may be added, moved or removed in any edit, and
# the arms below still require every registered posture to be claimed and
# every claimed value to match the registry.


def _claim_census():
    got = {}
    for path, _k, name, _e, _r, _b in CLAIMS:
        key = (os.path.relpath(path, REPO).replace(os.sep, "/"), name)
        got[key] = got.get(key, 0) + 1
    return got


def test_the_claim_population_is_not_empty():
    assert CLAIMS, "no posture marker found under %s" % (ROOTS,)
    kinds = set(k for _p, k, _n, _e, _r, _b in CLAIMS)
    assert kinds == set(KINDS), kinds
    # every claimed region yields at least one comparable pair, or the claim is
    # decorative
    empty = [(os.path.relpath(p, REPO), n, k) for p, k, n, _e, r, _b in CLAIMS
             if not _pairs(r, set(model_io.posture_fix_set(n)))]
    assert not empty, empty


def test_every_posture_has_a_claimed_copy_besides_its_own_record():
    """Every registered posture carries its `certifies` claim and at least one
    claimed copy (`records` or `prose`) anywhere in the swept tree, so each
    registry value is compared against a restatement as well as its record.
    Where the copies sit and how many there are is not pinned."""
    copies = {}
    for _path, kind, name, _e, _r, _b in CLAIMS:
        copies.setdefault(name, set()).add(kind)
    missing = sorted(name for name in model_io.postures()
                     if "certifies" not in copies.get(name, ())
                     or not copies.get(name, set()) - {"certifies"})
    assert not missing, (
        "posture(s) with no certifying claim or no claimed copy: %s -- claim "
        "a region that restates the values (the posture table of "
        "skill/stages/case-setup/reference/case-spec.md is one)" % missing)


# --------------------------------------------------------------------------
# the MACHINE copies of posture values
# --------------------------------------------------------------------------
def test_author_defaults_carry_the_envelope_values():
    """gen_deck authors an AUTHOR_DEFAULTS value whenever a spec does NOT name
    the posture that fixes the same key, so a re-certification that missed this
    table would author the superseded value on exactly the decks with no posture
    to protect them.  (build_schema must not import model_io -- model_io already
    imports schema_io -- so the de-duplication is this assertion, not a code
    edge.)

    The compared set is COMPUTED -- the table intersected with the union of every
    posture's fix set -- rather than listed here: AUTHOR_DEFAULTS is a growing
    table, and a hand-maintained list would silently leave its next posture-fixed
    entry uncompared.

    The union is built as a set of values PER KEY and the agreement is asserted
    BEFORE the comparison, because a plain dict update would resolve a genuine
    disagreement by registry order: two postures fixing one AUTHOR_DEFAULTS key
    to different values would silently compare the table against whichever came
    last, and the other would leave the arm. (model_io.validate_model refuses
    that pair when the two can be named together; this is the second lock, and
    it covers postures kept apart by an exclusion as well.)"""
    union = {}
    for name in model_io.postures():
        for key, val in model_io.posture_fix_set(name).items():
            union.setdefault(key, {})[name] = val
    keys = sorted(set(B.AUTHOR_DEFAULTS) & set(union))
    assert keys, ("no AUTHOR_DEFAULTS entry is fixed by any posture -- the arm "
                  "would pass on nothing (table %s, posture keys %s)"
                  % (sorted(B.AUTHOR_DEFAULTS), sorted(union)))
    for key in keys:
        by_posture = union[key]
        first = sorted(by_posture)[0]
        disagree = sorted(n for n, v in by_posture.items()
                          if not model_io._same_value(v, by_posture[first]))
        assert not disagree, (
            "postures disagree on %s: %s -- the registry must not fix one "
            "AUTHOR_DEFAULTS key to two values, or this arm would compare the "
            "table against whichever posture the iteration order reached last"
            % (key, sorted(by_posture.items())))
        got = B.AUTHOR_DEFAULTS[key]["author_default"]
        assert model_io._same_value(got, by_posture[first]), \
            (key, got, by_posture[first])


# --------------------------------------------------------------------------
# where the marker sits: a claim must not break the block it claims
# --------------------------------------------------------------------------
# A marker comment is a BLOCK-LEVEL construct in both markup languages: dropped
# between the delimiter row and the first data row of a GFM table it ends the
# table after its header, and dropped between two items of a reStructuredText
# `#.` list it splits one auto-enumerated list into two that both restart at 1.
# Neither produces a Sphinx or Markdown warning, so the zero-warning build gate
# cannot see it and this arm is the only detector.
_LIST_OPEN = re.compile(r'^(\s*)(?:[-*+]\s+|\d+[.)]\s+|\#\.\s+)')
_RST_RULE = re.compile(r'^([!-/:-@\[-`{-~])\1+$')


def _is_marker_line(line):
    return bool(RST_MARK.match(line) or MD_MARK.match(line))


def _host_indent(line):
    """The column at which the block `line` belongs to continues: a list item's
    own content column, else the line's own indent."""
    m = _LIST_OPEN.match(line)
    return len(m.group(0)) if m else len(line) - len(line.lstrip())


_SENTENCE_END = re.compile(r'[.!?:;]\s*[)\]"\'`*_]*\s*$')


def _ends_a_sentence(line):
    """True when `line` closes a sentence (or a clause introducing a block), so a
    marker placed after it does not cut one in half."""
    return bool(_SENTENCE_END.search(line.rstrip()))


def _is_block_boundary(line):
    """A line a marker may legitimately sit against: the file edge, a blank
    line, a fence or literal-block opener, or a heading."""
    if line is None or not line.strip():
        return True
    st = line.strip()
    if st.startswith("```") or st.startswith(".. code-block::") or st.endswith("::"):
        return True
    if st.startswith("#") and not st.startswith("#."):        # Markdown heading
        return True
    return bool(_RST_RULE.match(st))                          # rst under/overline


def _placement_problem(lines, i):
    """None when marker line `i` sits at a block boundary or at its host block's
    own continuation column; a message naming the defect otherwise."""
    prev = next((lines[j] for j in range(i - 1, -1, -1)
                 if not _is_marker_line(lines[j])), None)
    nxt = next((lines[j] for j in range(i + 1, len(lines))
                if not _is_marker_line(lines[j])), None)
    if (prev is not None and nxt is not None
            and prev.lstrip().startswith("|") and nxt.lstrip().startswith("|")):
        return "sits between two table rows -- it would end the table there"
    if _is_block_boundary(prev) or _is_block_boundary(nxt):
        return None
    ind = len(lines[i]) - len(lines[i].lstrip())
    host = _host_indent(prev)
    if ind != host:
        return ("sits at column %d inside a block that continues at column %d "
                "-- it would end that block" % (ind, host))
    if not _ends_a_sentence(prev):
        return ("interrupts a running sentence (the line before it ends %r) -- "
                "the rendered paragraph would break mid-sentence"
                % prev.rstrip()[-24:])
    return None


def _all_marker_lines():
    """[(relpath, line_no, text, problem)] for every marker in the swept tree."""
    out = []
    for path in _iter_files():
        lines = open(path, encoding="utf-8").read().split("\n")
        for i, line in enumerate(lines):
            if not _is_marker_line(line):
                continue
            out.append((os.path.relpath(path, REPO).replace(os.sep, "/"), i + 1,
                        line.strip(), _placement_problem(lines, i)))
    return out


def test_every_marker_sits_at_a_block_boundary():
    """A claim must not be paid for with the rendered structure of its page."""
    marks = _all_marker_lines()
    assert len(marks) >= len(CLAIMS), (len(marks), len(CLAIMS))
    bad = [(p, n, t, why) for p, n, t, why in marks if why]
    assert not bad, (
        "posture marker(s) inside a host block: %s -- move the marker to a "
        "block boundary (blank line before or after) or indent it to the "
        "block's own continuation column" % bad)


def test_the_placement_check_recognizes_the_shapes_it_polices(tmp_path):
    """Guard the guard: the three defect shapes are reported and the three legal
    placements are not, so the arm above cannot pass by finding nothing."""
    table = ["| a | b |", "|---|---|", "<!-- posture: prose x -->", "| 1 | 2 |"]
    assert _placement_problem(table, 2)
    listing = ["#. one", "", ".. posture: prose x", "", "#. two"]
    assert _placement_problem(listing, 2) is None      # blank on both sides
    bullet = ["- item text.", "<!-- posture: prose x -->", "  continued text"]
    assert _placement_problem(bullet, 1)               # column 0 inside a bullet
    fixed = ["- item text.", "  <!-- posture: prose x -->", "  continued text"]
    assert _placement_problem(fixed, 1) is None        # indented into the bullet
    para = ["prose line one.", ".. posture: prose x", "prose line two"]
    assert _placement_problem(para, 1) is None         # after a finished sentence
    cut = ["a sentence that runs", ".. posture: prose x", "on to here."]
    assert _placement_problem(cut, 1)                  # split mid-sentence
    fence = ["  <!-- posture: certifies x -->", "", "  ```", "  k 1", "  ```"]
    assert _placement_problem(fence, 0) is None        # file edge / blank after


# --------------------------------------------------------------------------
# the certifying record's SECTION is a pointer a re-certifier follows
# --------------------------------------------------------------------------
def test_a_certifies_marker_lies_inside_the_declared_section():
    """`certifying_record.section` is the place a re-certification edits first.
    model_io.validate_model already refuses a section that is not a heading of
    the declared file; this arm closes the other half -- the posture's own
    `certifies` claim must live INSIDE that section, not merely in that file."""
    for name, rec in model_io.postures().items():
        cr = rec["certifying_record"]
        span = model_io.section_span(cr["file"], cr["section"])
        assert span, (name, cr["file"], cr["section"])
        path = os.path.join(REPO, cr["file"])
        lines = open(path, encoding="utf-8").read().split("\n")
        hits = [i + 1 for i, ln in enumerate(lines)
                if _is_marker_line(ln)
                and _parse_marker((RST_MARK.match(ln) or MD_MARK.match(ln))
                                  .group(1))[:2] == ("certifies", name)]
        assert len(hits) == 1, (name, hits)
        assert span[0] <= hits[0] <= span[1], (
            "%s: its `certifies` claim is at %s:%d, outside the declared section "
            "%r (lines %d-%d)" % (name, cr["file"], hits[0], cr["section"],
                                  span[0], span[1]))


# --------------------------------------------------------------------------
# report (never fails): unclaimed regions that restate a posture value
# --------------------------------------------------------------------------
def test_report_unclaimed_statements_of_posture_values(capsys):
    """A REPORT arm, not a gate: the claim is opt-in by design, so an unclaimed
    same-value restatement is legitimate -- but it is also the drift surface the
    registry exists to shrink, so list it at every landing instead of leaving it
    to inspection.  The assertion is anti-vacuity only."""
    claimed = {}
    for path, _k, name, _e, region, _b in CLAIMS:
        rel = os.path.relpath(path, REPO).replace(os.sep, "/")
        claimed.setdefault(rel, set()).update(
            ln.strip() for ln in region if ln.strip())
    fixes = dict((n, model_io.posture_fix_set(n)) for n in model_io.postures())
    report = []
    for path in _iter_files():
        rel = os.path.relpath(path, REPO).replace(os.sep, "/")
        seen = claimed.get(rel, set())
        for i, line in enumerate(open(path, encoding="utf-8").read().split("\n")):
            if not line.strip() or line.strip() in seen or _is_marker_line(line):
                continue
            for name, fx in fixes.items():
                for k, v in _pairs([line], set(fx)):
                    if model_io._same_value(v, fx[k]):
                        report.append((rel, i + 1, name, k, v))
    by_pair = {}
    for rel, ln, name, k, v in report:
        by_pair.setdefault((rel, name), []).append(ln)
    claimed_pairs = set(_claim_census())
    adjacent = sorted(k for k in by_pair if k in claimed_pairs)
    with capsys.disabled():
        print("\nunclaimed statements of a posture key at the posture's own "
              "value: %d, in %d (file, posture) pairs; %d of those pairs sit in "
              "a file that already carries a claim for the same posture (the "
              "adjacent-copy class, listed below)"
              % (len(report), len(by_pair), len(adjacent)))
        for key in adjacent:
            lns = by_pair[key]
            print("  %-52s %-24s %d line(s): %s"
                  % (key[0], key[1], len(lns),
                     ", ".join(str(x) for x in lns[:10])))
    assert fixes and any(claimed.values()), (len(fixes), len(claimed))
