import pytest
from callgrind_out import Counts
from report import Header, Side, compare, render


def test_compare_sorts_by_ct_delta():
    cmp = compare(
        Side('base', [{'a': Counts(100, 100), 'b': Counts(100, 100)}]),
        Side('head', [{'a': Counts(101, 101), 'b': Counts(90, 90)}]),
    )
    assert [r.name for r in cmp.rows] == ['b', 'a']
    assert cmp.rows[0].delta_ct_pct == pytest.approx(-10.0)
    assert cmp.rows[0].delta_ir_pct == pytest.approx(-10.0)


def test_compare_unstable():
    cmp = compare(
        Side('base', [{'a': Counts(100, 1)}, {'a': Counts(103, 1)}]),
        Side('head', [{'a': Counts(100, 1)}, {'a': Counts(100, 1)}]),
    )
    assert cmp.unstable == ['a']
    assert cmp.rows == []


def test_compare_added_removed():
    cmp = compare(
        Side('base', [{'a': Counts(1, 1), 'gone': Counts(1, 1)}]),
        Side('head', [{'a': Counts(1, 1), 'new2': Counts(1, 1), 'new1': Counts(1, 1)}]),
    )
    assert cmp.added == ['new1', 'new2']
    assert cmp.removed == ['gone']
    assert [r.name for r in cmp.rows] == ['a']


def _header(mode='PGO', notes=()):
    return Header(base='v1', head='v2', mode=mode, python='3.13', selection='-k load', notes=list(notes))


def test_render_non_pgo_and_notes():
    cmp = compare(
        Side(
            'base',
            [
                {'a': Counts(100, 100), 'u': Counts(1, 1), 'gone': Counts(1, 1)},
                {'a': Counts(100, 100), 'u': Counts(2, 1), 'gone': Counts(1, 1)},
            ],
        ),
        Side(
            'head',
            [
                {'a': Counts(90, 90), 'u': Counts(1, 1), 'new': Counts(1, 1)},
                {'a': Counts(90, 90), 'u': Counts(1, 1), 'new': Counts(1, 1)},
            ],
        ),
    )
    out = render(cmp, _header('non-PGO', ['note one', 'note two']))
    assert 'non-PGO' in out
    assert 'note one' in out and 'note two' in out
    for name in ('a', 'u', 'new', 'gone'):
        assert name in out
    assert 'non-PGO' not in render(cmp, _header('PGO'))
