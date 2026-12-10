import envkey
import pytest


def test_measure_env_is_minimal_and_ignores_ambient(monkeypatch):
    monkeypatch.setenv('SSH_CONNECTION', 'x 1 y 2')
    env = envkey.measure_env('/v/measure', '/home/u/.cargo/bin', '/home/u')
    assert env == {
        'PATH': '/v/measure/bin:/home/u/.cargo/bin:/usr/local/bin:/usr/bin:/bin',
        'HOME': '/home/u',
        'LANG': 'C.UTF-8',
        'PYTHONHASHSEED': '0',
    }


def test_child_env_drops_empty_and_can_skip_inherit(monkeypatch):
    monkeypatch.setenv('FOO', 'bar')
    assert envkey.child_env({'VIRTUAL_ENV': '', 'A': '1'})['A'] == '1'
    assert 'VIRTUAL_ENV' not in envkey.child_env({'VIRTUAL_ENV': ''})
    assert envkey.child_env({'A': '1'}, inherit=False) == {'A': '1'}


def test_parse_marked_takes_marker_lines_only():
    text = 'warning: foo\nPC_VERSION=1.2\nnoise\nPC_FILE=/x/y.py\n'
    assert envkey.parse_marked(text, 'PC_VERSION') == '1.2'
    assert envkey.parse_marked(text, 'PC_FILE') == '/x/y.py'
    with pytest.raises(ValueError):
        envkey.parse_marked(text, 'PC_MISSING')


def test_cpu_fingerprint_uses_model_and_flags_hash():
    a = 'model name\t: X\nflags\t\t: a b c\n'
    assert envkey.cpu_fingerprint(a).startswith('X/')
    assert envkey.cpu_fingerprint(a) == envkey.cpu_fingerprint(a)
    assert envkey.cpu_fingerprint(a) != envkey.cpu_fingerprint(a.replace('a b c', 'a b'))


def test_bench_content_id_changes_with_bench_inputs_only():
    def make(tree):
        return lambda args: tree[tuple(args)]

    base = {('ls-tree', 'S', '--', *envkey.BENCH_INPUTS): 'A\n', ('ls-tree', '--name-only', 'S'): 'bench\nsrc\n'}
    same = dict(base)
    other = {**base, ('ls-tree', 'S', '--', *envkey.BENCH_INPUTS): 'B\n'}
    renamed = {**base, ('ls-tree', '--name-only', 'S'): 'bench\nsrc\nnew.py\n'}
    ident = envkey.bench_content_id(make(base), 'S')
    assert ident == envkey.bench_content_id(make(same), 'S')
    assert ident != envkey.bench_content_id(make(other), 'S')
    assert ident != envkey.bench_content_id(make(renamed), 'S')


def test_results_key_covers_every_component():
    k = envkey.results_key('id', 'fp', 'bench', 'expr', 2)
    assert k == envkey.results_key('id', 'fp', 'bench', 'expr', 2)
    for changed in (
        ('i2', 'fp', 'bench', 'expr', 2),
        ('id', 'f2', 'bench', 'expr', 2),
        ('id', 'fp', 'b2', 'expr', 2),
        ('id', 'fp', 'bench', 'e2', 2),
        ('id', 'fp', 'bench', 'expr', 3),
    ):
        assert envkey.results_key(*changed) != k


def test_rustc_identity_covers_release_and_commit():
    out = 'rustc 1.91.0\nbinary: rustc\ncommit-hash: f8297e351a40c1439a467bbbb6879088047f50b3\nrelease: 1.91.0\n'
    assert envkey.rustc_identity(out) == '1.91.0-f8297e351'
    assert envkey.rustc_identity(out.replace('f8297e351a', 'aaaaaaaaaa')) != envkey.rustc_identity(out)
