from pathlib import Path

import pytest
from pgo_audit import ALLOWED, Count, audit, classify, cold_helpers, encoder_methods, function_counts, helper_counts


ROOT = Path(__file__).resolve().parents[2]
DATA = Path(__file__).parent / 'data'
SHOW = (DATA / 'profdata_show.txt').read_text(encoding='utf-8')
# `llvm-profdata show` records of the scalar helper monomorphizations (block counts trimmed), after a training
# that never ran float lists / bool dicts, and after the current one.
COLD_HELPERS = (DATA / 'profdata_show_cold_scalar_helpers.txt').read_text(encoding='utf-8')
HOT_HELPERS = (DATA / 'profdata_show_hot_scalar_helpers.txt').read_text(encoding='utf-8')

SRC = """
impl Encoder for IntEncoder {
    fn load(&self) { if x { } }
    fn dump(&self) {}
    fn dump_format(&self) { fn load_format() {} }
}
impl<E: Encoder + Clone> Encoder for Checked<E> {
    fn load_format(&self) {}
}
impl ContainerEncoder for IntEncoder {
    fn load(&self) {}
}
"""


def test_encoder_methods():
    assert encoder_methods(SRC) == {'IntEncoder': {'load', 'dump', 'dump_format'}, 'Checked': {'load_format'}}


def test_encoder_methods_ignore_braces_in_literals_and_comments():
    src = r"""
impl<'a> Encoder for IntEncoder {
    fn load(&self, s: &'a str) { let _ = "}"; let _ = r#"} " }"#; let _ = '}'; }
    // a stray { in a comment
    fn dump(&self) { let _ = '{'; let _ = '\\'; /* { */ }
    fn load_format(&self) {}
}
"""
    assert encoder_methods(src) == {'IntEncoder': {'load', 'dump', 'load_format'}}


def test_audit_covers_all_encoders_in_source():
    assert len(encoder_methods((ROOT / 'src/serializer/encoders.rs').read_text(encoding='utf-8'))) >= 27


def test_function_counts_and_buckets():
    counts = function_counts(SHOW)
    assert counts['IntEncoder::load'].direct > 0
    assert counts['Checked::dump_format'].direct == 100100
    assert counts['BooleanEncoder::dump'] == Count(has_record=True, direct=0, credited=0)
    # standalone body is all-zero, only the copy inlined into Checked<StringEncoder>::load ran
    assert counts['StringEncoder::load'].direct == 0
    assert counts['StringEncoder::load'].credited == counts['Checked::load'].direct > 0
    assert counts['StringEncoder::dump'].credited == 3056  # array_dump_items::<StringEncoder>
    methods = {
        'IntEncoder': {'load'},
        'StringEncoder': {'load', 'dump'},
        'BooleanEncoder': {'dump'},
        'NeverEncoder': {'dump'},
        'NoneEncoder': {'load', 'dump'},
    }
    result = audit(methods, counts, {'NeverEncoder'})
    assert result.direct == ['IntEncoder::load', 'NoneEncoder::load']
    assert result.credited_only == ['StringEncoder::load']
    assert result.missing == ['BooleanEncoder::dump']
    assert result.no_record == ['NoneEncoder::dump', 'StringEncoder::dump']  # fixture has no standalone records


def test_credited_only_fails_unless_allowed():
    counts = {'X::load': Count(has_record=True, direct=0, credited=5)}
    result = audit({'X': {'load'}}, counts, set())
    assert result.failures({}) == ['X::load (credited-only: standalone body never ran)']
    assert result.failures({'X::load': 'only reached through the wrapper'}) == []


def test_method_without_a_record_fails():
    result = audit({'X': {'load'}}, {'X::load': Count(credited=5)}, set())
    assert result.no_record == ['X::load']
    assert len(result.failures({})) == 1


def test_allowed_entries_have_reasons():
    assert all(reason for reason in ALLOWED.values())


def test_unclassifiable_encoder_symbols_fail_loudly():
    with pytest.raises(ValueError):
        classify('_ZN10serpyco_rs10serializer8encoders10IntEncoder4load17h0123456789abcdefE')
    with pytest.raises(ValueError):
        classify('_RNvXCs9ouMbOns0ih_10serpyco_rsIB5_NtB5_7Encoder4load')


def test_function_counts_rejects_output_without_counts():
    with pytest.raises(ValueError):
        function_counts('Counters:\n  _RNvfoo:\n    Hash: 0x1\n    Counters: 1\n')


def test_cold_scalar_helpers_fail():
    assert cold_helpers(helper_counts(COLD_HELPERS)) == [
        f'{name}<{ty}> (zero counts: the training never runs this instantiation)'
        for name, ty in [
            ('array_dump_items', 'FloatEncoder'),
            ('array_load_items', 'FloatEncoder'),
            ('array_dump_format_items', 'FloatEncoder'),
            ('array_load_format_items', 'FloatEncoder'),
            ('dict_load_format_entries', 'FloatEncoder'),
            ('dict_load_format_entries', 'BooleanEncoder'),
        ]
    ]


def test_hot_scalar_helpers_pass():
    counts = helper_counts(HOT_HELPERS)
    assert len(counts) == 20
    assert cold_helpers(counts) == []
    # the first counter of a hot record can be 0 (pruned counters), so the max decides
    assert 'array_load_format_items<StringEncoder>' in counts
    assert counts['array_load_format_items<StringEncoder>'] > 0


def test_scalar_helper_without_a_record_fails():
    counts = helper_counts(HOT_HELPERS)
    del counts['array_dump_items<IntEncoder>']
    assert cold_helpers(counts) == ['array_dump_items<IntEncoder> (no profile record: helper inlined away or renamed)']


def test_helper_counts_ignore_dyn_and_non_helper_records():
    assert helper_counts(SHOW) == {'array_dump_items<StringEncoder>': 3056}
