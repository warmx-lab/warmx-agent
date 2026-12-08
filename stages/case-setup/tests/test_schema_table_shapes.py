"""The rule tables' row shapes (issue #347).

validate_deck.py reads a CROSS_FIELD row by 'when'/'assert'/'message' (and
the optional 'present'/'absent'), a FORBIDDEN_WHEN row by
'when'/'forbid'/'message' (and the optional 'unless_value'), a BC_PAIRINGS
row by 'a'/'b'/'value'/'note'.  A row written into the wrong table built,
passed the schema's mirror comparison, and made the validator raise
KeyError: 'forbid' on every deck its guard selected; build_schema.py
--check now refuses it.

  * every committed row has its table's shape;
  * the controls: a FORBIDDEN_WHEN row carrying 'assert' and no 'forbid',
    a CROSS_FIELD row without 'assert', a misspelled optional key, an empty
    forbid list and a BC_PAIRINGS row without its note are each refused;
  * --check exits 1 on such a row before it reads anything else.
"""
import sys

import pytest

import build_schema as B


def test_every_committed_row_has_its_tables_shape():
    assert B.check_table_shapes() == []


_GOOD_FW = {'when': 'i_amr == 0', 'forbid': ['pcg_blk_it'], 'message': 'm'}
_GOOD_CF = {'when': 'i_amr == 1', 'assert': 'Ny != 2', 'message': 'm'}


@pytest.mark.parametrize('table,row,needle', [
    # the row of the defect: the y rule first written into FORBIDDEN_WHEN
    ('FORBIDDEN_WHEN', {'when': 'i_ionosphere >= 1', 'assert': 'Ny >= 3',
                        'message': 'm'}, "missing key 'forbid'"),
    ('FORBIDDEN_WHEN', {'when': 'i_ionosphere >= 1', 'assert': 'Ny >= 3',
                        'message': 'm'}, "key 'assert' is not a key"),
    ('FORBIDDEN_WHEN', dict(_GOOD_FW, forbid=[]), 'non-empty list'),
    ('FORBIDDEN_WHEN', dict(_GOOD_FW, forbid='pcg_blk_it'), 'non-empty list'),
    ('CROSS_FIELD', {'when': 'i_amr == 1', 'message': 'm'},
     "missing key 'assert'"),
    ('CROSS_FIELD', dict(_GOOD_CF, presnet=['Ny']), "key 'presnet'"),
    ('CROSS_FIELD', dict(_GOOD_CF, assert_=''), "key 'assert_'"),
    ('CROSS_FIELD', dict(_GOOD_CF, message=''), 'non-empty string'),
    ('BC_PAIRINGS', {'a': 'iubc_x1', 'b': 'iubc_x2', 'value': 5},
     "missing key 'note'"),
])
def test_a_misshapen_row_is_refused(table, row, needle):
    good = {'CROSS_FIELD': [_GOOD_CF], 'FORBIDDEN_WHEN': [_GOOD_FW],
            'BC_PAIRINGS': [{'a': 'iubc_x1', 'b': 'iubc_x2', 'value': 5,
                             'note': 'n'}]}
    assert B.check_table_shapes(good) == []
    good[table] = good[table] + [row]
    found = B.check_table_shapes(good)
    assert any(needle in m for m in found), found


def test_check_refuses_a_misshapen_row(monkeypatch, capsys):
    bad = {'when': 'i_ionosphere >= 1', 'assert': 'Ny >= 3', 'message': 'm'}
    monkeypatch.setattr(B, 'FORBIDDEN_WHEN', B.FORBIDDEN_WHEN + [bad])
    monkeypatch.setattr(sys, 'argv', ['build_schema.py', '--check'])
    with pytest.raises(SystemExit) as e:
        B.main()
    assert e.value.code == 1
    assert "TABLE SHAPE: FORBIDDEN_WHEN row" in capsys.readouterr().out
