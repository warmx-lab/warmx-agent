"""The set_labels.f entry parse must be ENTRY-based, not line-based.

Issue #213 recorded a trap and called it undetectable: an entry whose
``lab(i)=`` sits on one source line while its ``fix/req/val`` tokens
continue onto the next is silently recorded as default NONE, required
True, fixed True.  The Fortran, syncHeader and the solver are all
correct in that shape, so the build stays green and only the generated
mirrors go wrong -- which is exactly what makes it expensive: issue #236
shipped an ``R_grav`` entry in that shape and the damage surfaced three
layers downstream, as a schema default of NONE, an annotated-template
``__SET__`` row, a ``validate_deck`` refusal of decks ``check_inputs``
accepts, and ``gen_deck`` refusing its own output.

Issue #236 closes the class.  The discriminator the withdrawn guard
missed is not a fix/req/val token -- those legitimately vary, ``vis``
having no ``val(i)=`` and ``z0`` no ``fix(i)=`` -- but the ``i = i + N``
ADVANCE, which every entry must carry exactly once.  A label line
without one is unfinished by construction.

These arms pin both shapes: the benign continuation (advance only) must
stay unchanged, and the defective continuation must now be read.
"""
import re

import build_schema as B


def _rows(text):
    """Parse a synthetic static block through the real entry joiner."""
    lines = text.splitlines()
    joined = B._join_entries(lines)
    out = {}
    for _idx, ln in joined:
        m = re.search(r"lab\(i\)\s*=\s*'([^']+)'", ln)
        if not m:
            continue
        vm = re.search(r"val\(i\)\s*=\s*([^\s;]+)", ln)
        out[m.group(1)] = {
            'val': vm.group(1) if vm else 'NONE',
            'req': 'req(i)=F' not in ln,
            'fix': 'fix(i)=F' not in ln,
        }
    return out


ONE_LINE = "      lab(i)='a_one' ; fix(i)=F; req(i)=F; val(i)=1.5 ; i=i+1"

# the benign shape: everything but the advance on the label line
BENIGN = ("      lab(i)='a_ben'       ; fix(i)=F; req(i)=F; val(i)=2.5\n"
          "     &                                                ;i=i+1")

# the defective shape issue #236 shipped: val continues onto line 2
DEFECT = ("      lab(i)='a_def'         ;           req(i)=F\n"
          "      val(i)=6375427.98527    ; i=i+1")


def test_one_line_entry_is_read():
    r = _rows(ONE_LINE)['a_one']
    assert r['val'] == '1.5' and r['req'] is False and r['fix'] is False


def test_benign_advance_continuation_is_unchanged():
    """'ipot_tol' shape: only the advance continues, tokens already read."""
    r = _rows(BENIGN)['a_ben']
    assert r['val'] == '2.5', r
    assert r['req'] is False and r['fix'] is False


def test_defective_token_continuation_is_now_read():
    """The issue #213 trap: val(i)= on the continuation line.

    Before the join this recorded val NONE / req True / fix True.
    """
    r = _rows(DEFECT)['a_def']
    assert r['val'] == '6375427.98527', r
    assert r['req'] is False, r
    assert r['fix'] is True, r          # no fix(i)=F anywhere -> fixed


def test_join_does_not_swallow_the_next_entry():
    """An advance-less entry must not absorb the label that follows it."""
    text = ("      lab(i)='a_bad'         ;           req(i)=F\n"
            "      lab(i)='a_next' ; fix(i)=F; req(i)=F; val(i)=9.0 ; i=i+1")
    r = _rows(text)
    assert set(r) == {'a_bad', 'a_next'}, r
    assert r['a_next']['val'] == '9.0'


def test_real_R_grav_entry_carries_its_default():
    """The live file must expose R_grav's default, not NONE -- the
    regression that motivated this arm."""
    rows = {r['name']: r for r in B.parse_set_labels()}
    assert 'R_grav' in rows
    assert rows['R_grav']['default'] not in (None, 'NONE'), rows['R_grav']
    assert float(rows['R_grav']['default']) > 1.0e6


def test_no_static_entry_lost_its_default_to_the_trap():
    """Whole-file sweep for the trap's actual signature.

    A NONE default is legitimate for an entry that genuinely carries no
    ``val(i)=`` -- ``vis`` is the standing example, which is precisely
    why the withdrawn guard could not use a token test.  The defect is
    an entry whose source DOES set a default and whose parse lost it,
    so the sweep compares the two directly.
    """
    lines = open(B.SET_LABELS).read().splitlines()
    entries = {}
    for _idx, ln in B._join_entries(lines):
        m = re.search(r"lab\(i\)\s*=\s*'([^']+)'", ln)
        if m:
            entries[m.group(1)[:18]] = ln
    bad = []
    for r in B.parse_set_labels():
        src = entries.get(r['name'])
        if src is None:
            continue
        if 'val(i)=' in src.replace(' ', '') and \
           r.get('default') in (None, 'NONE'):
            bad.append(r['name'])
    assert not bad, bad
