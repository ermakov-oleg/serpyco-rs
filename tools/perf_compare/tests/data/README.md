# Test data

`sample_profile/` holds callgrind `.out` files produced by `codspeed run` 5.8.1 (simulation mode) over
`bench/test_codec_encoders.py -k 'load_date or dump_uuid'` (6 benchmarks). Cost lines are stripped (only headers
and `totals:` remain) and the home path is sanitized.

- `70413.out`: the pytest process, one `part` per benchmark.
- `70407.out`: a wrapper process with no benchmarks (`totals: 0`); the parser must tolerate it.
