from pathlib import Path

import pytest
from pgo_audit import ALLOWED, Count, audit, classify, encoder_methods, function_counts


ROOT = Path(__file__).resolve().parents[2]
SHOW = (Path(__file__).parent / 'data' / 'profdata_show.txt').read_text()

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


def test_audit_covers_all_encoders_in_source():
    assert len(encoder_methods((ROOT / 'src/serializer/encoders.rs').read_text())) >= 27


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
