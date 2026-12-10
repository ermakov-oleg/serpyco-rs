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
        Side('base', [{'a': Counts(100_000, 1)}, {'a': Counts(102_000, 1)}]),
        Side('head', [{'a': Counts(100_000, 1)}, {'a': Counts(100_000, 1)}]),
    )
    assert cmp.unstable == ['a']
    assert cmp.rows == []


@pytest.mark.parametrize(
    ('ir_reps', 'stable'),
    [
        ((8_000, 8_207), True),
        ((100_000, 101_500), False),
        ((10_000_000, 10_005_000), True),
        ((10_000_000, 10_020_000), False),
    ],
    ids=['207-of-8000', '1500-of-100000', '0.05pct-of-10M', '0.2pct-of-10M'],
)
def test_compare_ir_spread_tolerance(ir_reps, stable):
    base = Side('base', [{'a': Counts(ir, 1)} for ir in ir_reps])
    head = Side('head', [{'a': Counts(ir_reps[0], 1)}])
    cmp = compare(base, head)
    assert (cmp.unstable == []) is stable
    assert ([r.name for r in cmp.rows] == ['a']) is stable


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


def test_compare_unstable_third_rep_only():
    reps = [{'a': Counts(100_000, 1)}, {'a': Counts(100_000, 1)}, {'a': Counts(101_500, 1)}]
    cmp = compare(Side('base', reps), Side('head', [{'a': Counts(100_000, 1)}]))
    assert cmp.unstable == ['a']
    assert cmp.rows == []


def test_compare_missing_from_rep_is_unstable():
    full = {'a': Counts(100, 1), 'b': Counts(100, 1)}
    cmp = compare(Side('base', [full, {'a': Counts(100, 1)}]), Side('head', [full]))
    assert cmp.unstable == ['b']
    assert [r.name for r in cmp.rows] == ['a']


def test_compare_missing_from_rep0_is_unstable():
    full = {'a': Counts(100, 1), 'b': Counts(100, 1)}
    cmp = compare(Side('base', [{'a': Counts(100, 1)}, full]), Side('head', [full]))
    assert cmp.unstable == ['b']


def test_compare_empty_reps_raises():
    with pytest.raises(ValueError):
        compare(Side('base', []), Side('head', [{'a': Counts(1, 1)}]))


def test_render_non_pgo_and_notes():
    cmp = compare(
        Side(
            'base',
            [
                {'ok_bench': Counts(100_000, 100), 'flaky_bench': Counts(1, 1), 'removed_bench': Counts(1, 1)},
                {'ok_bench': Counts(100_000, 100), 'flaky_bench': Counts(2_000, 1), 'removed_bench': Counts(1, 1)},
            ],
        ),
        Side(
            'head',
            [
                {'ok_bench': Counts(90_000, 90), 'flaky_bench': Counts(1, 1), 'added_bench': Counts(1, 1)},
                {'ok_bench': Counts(90_000, 90), 'flaky_bench': Counts(1, 1), 'added_bench': Counts(1, 1)},
            ],
        ),
    )
    out = render(cmp, _header('non-PGO', ['note one', 'note two']))
    assert 'Ir spread between repetitions > max(1000, 0.1%)' in out
    assert 'non-PGO' in out
    assert 'note one' in out and 'note two' in out
    assert 'ok_bench' in out
    sections = {
        'Unstable': 'flaky_bench',
        'Added': 'added_bench',
        'Removed': 'removed_bench',
    }
    for heading, name in sections.items():
        assert heading in out
        assert out.index(name, out.index(heading)) > out.index(heading)
    assert out.count('flaky_bench') == 1
    assert 'non-PGO' not in render(cmp, _header('PGO'))


def test_render_hides_row_within_noise():
    cmp = compare(
        Side('base', [{'small': Counts(8_000, 8_000), 'real': Counts(10_000_000, 10_000_000)}]),
        Side('head', [{'small': Counts(8_207, 8_207), 'real': Counts(10_050_000, 10_050_000)}]),
    )
    out = render(cmp, _header())
    assert 'small' not in out
    assert 'real' in out
    assert '1 benchmarks within noise (|dIr| <= max(1000, 0.1%)) not shown' in out


def test_render_shows_row_beyond_noise():
    cmp = compare(
        Side('base', [{'real': Counts(10_000_000, 10_000_000)}]),
        Side('head', [{'real': Counts(10_050_000, 10_050_000)}]),
    )
    out = render(cmp, _header())
    assert '+0.50%' in out
    assert 'within noise' not in out


def test_render_all_rows_within_noise():
    cmp = compare(
        Side('base', [{'a': Counts(8_000, 8_000), 'b': Counts(10_000_000, 10_000_000)}]),
        Side('head', [{'a': Counts(8_207, 8_207), 'b': Counts(10_005_000, 10_005_000)}]),
    )
    out = render(cmp, _header())
    assert 'no changes beyond noise (2 benchmarks compared)' in out
    assert 'Ct base' not in out
    assert 'within noise' not in out


def test_render_prints_results_dirs():
    h = _header()
    h.results = ('/w/results/k1', '/w/results/k2')
    cmp = compare(Side('base', [{'a': Counts(1, 1)}]), Side('head', [{'a': Counts(1, 1)}]))
    assert 'results: base /w/results/k1  head /w/results/k2' in render(cmp, h)
