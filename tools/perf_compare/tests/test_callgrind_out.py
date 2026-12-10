from pathlib import Path

import pytest
from callgrind_out import Counts, ProfileError, parse_profile_dirs


DATA = Path(__file__).parent / 'data'

NODE_IDS = {
    'bench/test_codec_encoders.py::test_dump_uuid[json]',
    'bench/test_codec_encoders.py::test_dump_uuid[msgpack]',
    'bench/test_codec_encoders.py::test_load_date[json]',
    'bench/test_codec_encoders.py::test_load_date[msgpack]',
    'bench/test_codec_encoders.py::test_load_datetime[json]',
    'bench/test_codec_encoders.py::test_load_datetime[msgpack]',
}


def test_parse_sample_profile():
    result = parse_profile_dirs([DATA / 'sample_profile'])
    assert set(result) == NODE_IDS
    assert result['bench/test_codec_encoders.py::test_dump_uuid[json]'] == Counts(ir=9802689, ct=526671782)


def test_empty_dir_raises(tmp_path):
    with pytest.raises(ProfileError):
        parse_profile_dirs([tmp_path])


def test_duplicate_across_dirs_raises():
    d = DATA / 'sample_profile'
    with pytest.raises(ProfileError, match='duplicate'):
        parse_profile_dirs([d, d])


def test_zero_ir_raises(tmp_path):
    (tmp_path / '1.out').write_text('desc: Trigger: Client Request: bench/x.py::test_a\nevents: Ir Ct\ntotals: 0 5\n')
    with pytest.raises(ProfileError, match='Ir'):
        parse_profile_dirs([tmp_path])


def test_no_benchmarks_raises(tmp_path):
    (tmp_path / '1.out').write_text('desc: Trigger: Program termination\nevents: Ir Ct\ntotals: 0 0\n')
    with pytest.raises(ProfileError):
        parse_profile_dirs([tmp_path])


def test_zero_ct_raises(tmp_path):
    (tmp_path / '1.out').write_text('desc: Trigger: Client Request: bench/x.py::test_a\nevents: Ir Ct\ntotals: 5 0\n')
    with pytest.raises(ProfileError):
        parse_profile_dirs([tmp_path])


def test_missing_ct_column_raises(tmp_path):
    (tmp_path / '1.out').write_text('desc: Trigger: Client Request: bench/x.py::test_a\nevents: Ir Dr\ntotals: 5 5\n')
    with pytest.raises(ProfileError):
        parse_profile_dirs([tmp_path])


def test_short_totals_raises(tmp_path):
    (tmp_path / '1.out').write_text('desc: Trigger: Client Request: bench/x.py::test_a\nevents: Ir Ct\ntotals: 5\n')
    with pytest.raises(ProfileError):
        parse_profile_dirs([tmp_path])
