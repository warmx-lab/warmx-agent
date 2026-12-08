"""Every emitted deck record fits the solver's split_line buffers (issue #212).

param_reader.f stores at most 30 fields and 200 characters per record
(i_end(30) and character(200) string1, declared in param_reader.f read_params()
and tested in param_reader.f split_line()) and there is NO inline comment
syntax -- '#' opens a comment only as byte 1 of a line
(param_reader.f split_line()), so every word of a trailing annotation is an ordinary
field of the record. gen_deck.py used to paste each parameter's full schema description
after the value, which pushed 21 of the ALO2D records (and 96 of the 371 schema
parameters, were they emitted) past those buffers.

The fix is by construction: gen_template.deck_record is the one record
formatter for this stage, and it re-tests the line it assembled with
validate_deck.record_overflow -- the same predicate the validator applies to a
deck on disk -- so an emitted record and the verdict on it cannot disagree.
"""
import os

import pytest

import schema_io
import validate_deck as vd
from conftest import example_decks
from gen_template import CUT_MARK, deck_record, trim_comment

P = schema_io.get_parameters()

# value tokens spanning the shapes the emitter actually writes, including the
# widest ones (the -99999 sentinel and an eight-digit step count)
VALUES = ['0', '1', '-99999.0', '1.0e-09', '172800.0', '99999999']

# descriptions short enough to be emitted verbatim -- the class the retired
# post-processor cut at its first clause boundary anyway, dropping units
# markers and leaving a parenthesis unbalanced
FITTING = ['t_finish', 'i_wave_source', 'R_earth', 'nt_restart', 'z_tmean2', 'iono_date']


def raw_record(name, val):
    """The pre-fix emitter: the untrimmed schema description pasted inline."""
    rec = P[name]
    units = (' [%s]' % rec['units']) if rec.get('units') else ''
    return '%-16s %-14s # %s%s' % (name, val, rec.get('description', ''), units)


def emitted(name, val):
    rec = P[name]
    return deck_record(name, val, rec.get('description', ''), rec.get('units'))[0]


def emitted_req(name, val):
    """The TAGGED form: what gen_deck.py and deck_annotate.py write for a
    record this deck's own flag values make required."""
    rec = P[name]
    return deck_record(name, val, rec.get('description', ''), rec.get('units'),
                       tag='[REQ]')[0]


# The offender set is MEASURED, never listed: a hardcoded name list would be a
# second parameter catalog (check_single_source.py) and would go stale as
# descriptions are edited. 96 of the 371 schema parameters overflow the raw
# form today; the shipped decks between them emit 21 of those.
OVERFLOWERS = sorted(n for n in P if vd.record_overflow(raw_record(n, '1')))


def shipped_deck_offenders():
    """Parameters the shipped decks actually emit whose untrimmed description
    would overrun the buffers -- the exact class issue #212 reported."""
    names = set()
    for _name, deck, _mesh in example_decks():
        with open(deck) as f:
            for line in f:
                if line.startswith('#') or not line.strip():
                    continue
                bn = vd.base_name(line.split()[0])
                if bn in P and bn in set(OVERFLOWERS):
                    names.add(bn)
    return sorted(names)


AMR_OVERFLOWERS = [n for n in OVERFLOWERS if n.startswith(('amr_', 'i_amr', 'z_amr'))]


def test_every_schema_parameter_emits_a_clamp_safe_record():
    """A1: sweep the whole schema x every value shape the emitter writes."""
    over = [(n, v) for n in P for v in VALUES if vd.record_overflow(emitted(n, v))]
    assert not over, over
    assert len(P) * len(VALUES) >= 1788          # the sweep really ran


def test_the_required_tagged_record_is_clamp_safe_and_loses_nothing():
    """A1 with the deck anatomy's '[REQ]' tag, which costs 6 characters and one
    field of the record buffers.

    Both deck emitters now write the tag (gen_deck.py from a case spec,
    deck_annotate.py from an existing deck), so the clamp guarantee has to
    cover the TAGGED form too -- and, since the tag rides inside the same
    budget as the comment, adding it must not truncate a record that fit
    without it: the sweep asserts ZERO newly shortened records as well as zero
    overflows."""
    over = [(n, v) for n in P for v in VALUES
            if vd.record_overflow(emitted_req(n, v))]
    assert not over, over
    cut = [(n, v) for n in P for v in VALUES
           if emitted_req(n, v).endswith(CUT_MARK)
           and not emitted(n, v).endswith(CUT_MARK)]
    assert not cut, cut[:5]
    assert len(P) * len(VALUES) >= 1788          # the sweep really ran


def test_shipped_decks_carry_the_tag_inside_the_buffers():
    """End to end on the artifacts: every '[REQ]'-tagged record on disk fits,
    and the class is not empty (the twelve boundary-condition flags alone are
    unconditionally required on every deck)."""
    tagged = 0
    for name, deck, _mesh in example_decks():
        with open(deck) as f:
            rows = [ln.rstrip('\n') for ln in f
                    if not ln.startswith('#') and ln.strip()]
        for row in rows:
            if '# [REQ]' in row:
                tagged += 1
                assert not vd.record_overflow(row), (name, row)
    if not tagged:
        pytest.skip("example decks not present")
    assert tagged >= 150, tagged


@pytest.mark.parametrize("name", OVERFLOWERS)
def test_known_overflowing_parameters_are_pinned(name):
    """A2: the defect (raw form overflows) and the fix (emitted form does not),
    pinned together so a future emitter change cannot silently reintroduce it."""
    assert vd.record_overflow(raw_record(name, '1'))
    assert not vd.record_overflow(emitted(name, '1'))


def test_the_overflow_class_is_large_and_covers_amr():
    """A2 scope: the reported '~22 ALO2D parameters' understates the class --
    96 of the 371 schema parameters overflow the raw form, nine of them in the
    AMR family, so an IonoAMR-shaped spec hit the identical refusal.
    Measured, not listed, so an edited description cannot leave a stale pin."""
    assert len(OVERFLOWERS) >= 90, len(OVERFLOWERS)
    assert len(AMR_OVERFLOWERS) >= 9, AMR_OVERFLOWERS


def test_shipped_decks_carry_the_reported_offenders():
    """A2 (the reported class): the shipped decks emit 21 parameters whose
    untrimmed description overruns the buffers -- the records that made
    `gen_deck.py ALO2D/<case>/case-spec.json -o` exit 1. Every one of them is
    clamp-safe in the emitted form, and the committed decks are clamp-clean."""
    offenders = shipped_deck_offenders()
    assert len(offenders) >= 21, offenders
    for name in offenders:
        assert not vd.record_overflow(emitted(name, '1')), name
    for _name, deck, _mesh in example_decks():
        with open(deck) as f:
            bad = [ln.rstrip('\n') for ln in f
                   if not ln.startswith('#') and ln.strip()
                   and vd.record_overflow(ln.rstrip('\n'))]
        assert not bad, (deck, bad[:2])


@pytest.mark.parametrize("name", FITTING)
def test_already_fitting_description_is_returned_verbatim(name):
    """A3: the already-fits test runs FIRST. Cutting a fitting description at
    its first clause boundary is the retired post-processor's defect."""
    if name not in P:
        pytest.skip("%s is not a current schema parameter" % name)
    rec = P[name]
    desc = ' '.join(rec.get('description', '').split())
    text, how = trim_comment(desc)
    assert how == 'whole' and text == desc
    line = emitted(name, '0')
    assert desc in line and CUT_MARK not in line
    if rec.get('units'):
        assert '[%s]' % rec['units'] in line


def test_already_fitting_specific_texts_survive_intact():
    """A3 (explicit): the three payloads the post-processor mangled."""
    if 'i_wave_source' in P:
        assert ('none (0) or the gravity-wave source (1)'
                in emitted('i_wave_source', '0'))
    for name, unit in (('t_finish', 's'), ('R_earth', 'm')):
        if name in P and P[name].get('units'):
            assert '[%s]' % unit in emitted(name, '0')


def test_trimmed_comment_is_never_empty_and_never_bare():
    """A4: no parameter loses its purpose statement to the budget."""
    thin = []
    for n in P:
        line = emitted(n, '0')
        comment = line.split('#', 1)[1].strip() if '#' in line else ''
        words = [w for w in comment.replace(CUT_MARK.strip(), '').split() if w]
        if len(words) < 3:
            thin.append((n, comment))
    assert not thin, thin


def test_hard_guarantee_fires_on_a_pathological_record():
    """A5: the final guard loop, which no current schema record reaches."""
    kw = 'i_tau_open_neutral'                     # the widest real label, 18 chars
    val = 'x' * 40
    desc = ' '.join('supercalifragilistic%02d' % i for i in range(25))
    line, rest = deck_record(kw, val, desc)
    assert not vd.record_overflow(line)
    assert line.startswith(kw) and val in line
    assert rest                                   # the full prose is reported back


BOUNDARY = [
    ('kw ' + ' '.join('%d' % i for i in range(28)), False),   # 29 fields
    ('kw ' + ' '.join('%d' % i for i in range(29)), False),   # 30 fields
    ('kw ' + ' '.join('%d' % i for i in range(30)), True),    # 31 fields
    ('kw ' + 'a' * 196, False),                               # 198 stored chars
    ('kw ' + 'a' * 197, False),                               # 199 stored chars
    ('kw ' + 'a' * 198, False),                               # 200 stored chars
    ('kw ' + 'a' * 199, True),                                # 201 -> truncated
    ('kw ' + 'a' * 197 + ' tail', True),                      # buffer full, drop
]


@pytest.mark.parametrize("line,over", BOUNDARY)
def test_record_overflow_matches_clamp_tokens(line, over):
    """A6: the public predicate is exactly the clamp mirror, so the emitter and
    the validator cannot drift apart at the boundary."""
    assert vd.record_overflow(line) is bool(vd._clamp_tokens(line)[1])
    assert vd.record_overflow(line) is over


def test_cut_mark_marks_every_shortened_record():
    """A record carries CUT_MARK exactly when it does not carry the whole
    description. A clause cut reads as a finished sentence but can still drop
    the enum value the deck itself sets, so it must be marked too: the review
    found `i_ionosphere 2` shipped with a comment documenting only 0 and 1."""
    whole, clause, word = 0, 0, 0
    for n in P:
        _, how = trim_comment(P[n].get('description', ''))
        line = emitted(n, '0')
        if how == 'whole':
            whole += 1
            assert not line.endswith(CUT_MARK), n
        else:
            clause += (how == 'clause')
            word += (how == 'word')
            assert line.endswith(CUT_MARK), n
    assert whole and clause and word          # all three paths are exercised


def test_clause_cut_enum_descriptions_are_marked():
    """The reported records by name: each drops enum values at its first
    clause boundary, and each must end visibly truncated."""
    for name in ('i_ionosphere', 'i_ipot_bc_x1', 'i_iono_bc_clamp', 'b_dip'):
        if name not in P:
            continue
        _, how = trim_comment(P[name].get('description', ''))
        assert how == 'clause', (name, how)
        assert emitted(name, '2').endswith(CUT_MARK), name


def test_shipped_two_way_decks_show_the_i_ionosphere_comment_truncated():
    """End to end on the artifact the reader actually opens: the TwoWay decks
    set i_ionosphere 2 while the trimmed comment documents 0 and 1 only, so the
    emitted line must say so. Read on the two-way deck of the NZ2D W3
    window, whose absence fails the test."""
    seen = 0
    for name, deck, _mesh in example_decks():
        if name != 'NZ2D/W3_20250625/TwoWay':
            continue
        with open(deck) as f:
            rows = [ln.rstrip('\n') for ln in f
                    if ln.split()[:1] == ['i_ionosphere']]
        assert len(rows) == 1, (name, rows)
        assert rows[0].split()[1] == '2', rows[0]
        assert rows[0].endswith(CUT_MARK), rows[0]
        seen += 1
    assert seen == 1, seen


def test_clamp_loop_fires_and_keeps_the_marker():
    """The clamp loop is not dead code: on the template path a record carries
    its required_condition after the description, and every parameter whose
    combined annotation outruns the budget reaches the clamp. It pops from the
    END of the assembled text, so the marker must survive the pop -- a
    clamp-driven truncation that silently dropped the marker is what the
    review reported. The firing set is MEASURED over the conditionally
    required parameters, never listed, so an edited description or a retired
    key cannot leave a stale name behind."""
    fired = []
    conditional = 0
    for name, rec in sorted(P.items()):
        cond = rec.get('required_condition') or ''
        if not cond:
            continue
        conditional += 1
        line, rest = deck_record(name, '2', rec.get('description', ''),
                                 units=rec.get('units'),
                                 extra='  | %s' % cond, vwidth=12,
                                 tag='[req?]')
        assert not vd.record_overflow(line), name
        if not rest:
            continue
        # the emitted text really is shorter than the annotation it stands for
        assert not line.endswith(rest), name
        assert line.endswith(CUT_MARK), line
        fired.append(name)
    assert conditional >= 20, conditional
    assert len(fired) >= 6, fired


def test_template_artifact_marks_every_shortened_record():
    """The committed template: every record whose annotation continues on the
    following '#' line ends in CUT_MARK."""
    path = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), 'warmx_inp.template.annotated')
    if not os.path.isfile(path):
        pytest.skip("template artifact not present")
    with open(path) as f:
        rows = [ln.rstrip('\n') for ln in f]
    pairs = [(rows[i], rows[i + 1]) for i in range(len(rows) - 1)
             if not rows[i].startswith('#') and rows[i].strip()
             and rows[i + 1].startswith('#   ')]
    assert len(pairs) >= 50, len(pairs)
    unmarked = [a for a, _b in pairs if not a.endswith(CUT_MARK)]
    assert not unmarked, unmarked[:3]
