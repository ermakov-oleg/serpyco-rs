from pathlib import Path

import pytest
from pgo_audit import classify, encoder_methods, function_counts, missing, pre_inlined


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


def test_function_counts_and_missing():
    counts = function_counts(SHOW)
    assert counts['IntEncoder::load'] > 0
    assert counts['Checked::dump_format'] == 100100
    assert counts['BooleanEncoder::dump'] == 0
    # inlined into Checked<StringEncoder>::load, so the standalone zero record does not count
    assert counts['StringEncoder::load'] == counts['Checked::load'] > 0
    assert counts['StringEncoder::dump'] == 3056  # array_dump_items::<StringEncoder>
    methods = {
        'IntEncoder': {'load'},
        'StringEncoder': {'load'},
        'BooleanEncoder': {'dump'},
        'NeverEncoder': {'dump'},
    }
    assert missing(methods, counts, {'NeverEncoder'}) == ['BooleanEncoder::dump']


def test_methods_without_a_record_are_pre_inlined_not_missing():
    counts = {'IntEncoder::load': 5}
    methods = {'IntEncoder': {'load', 'dump'}}
    assert missing(methods, counts, set()) == []
    assert pre_inlined(methods, counts, set()) == ['IntEncoder::dump']


def test_type_without_any_record_is_missing():
    assert missing({'DeadEncoder': {'load'}}, {}, set()) == [
        'DeadEncoder (no profile record for any method: new or dead encoder)'
    ]


def test_unclassifiable_encoder_symbols_fail_loudly():
    with pytest.raises(ValueError):
        classify('_ZN10serpyco_rs10serializer8encoders10IntEncoder4load17h0123456789abcdefE')
    with pytest.raises(ValueError):
        classify('_RNvXCs9ouMbOns0ih_10serpyco_rsIB5_NtB5_7Encoder4load')


def test_function_counts_rejects_output_without_counts():
    with pytest.raises(ValueError):
        function_counts('Counters:\n  _RNvfoo:\n    Hash: 0x1\n    Counters: 1\n')
