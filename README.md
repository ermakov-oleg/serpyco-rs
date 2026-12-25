# serpyco-rs: a serializer for python dataclasses
[![PyPI version](https://img.shields.io/pypi/v/serpyco-rs.svg)](https://pypi.org/project/serpyco-rs) [![Python
versions](https://img.shields.io/pypi/pyversions/serpyco-rs.svg)](https://pypi.org/project/serpyco-rs) [![CI status](https://github.com/ermakov-oleg/serpyco-rs/actions/workflows/CI.yml/badge.svg)](https://github.com/ermakov-oleg/serpyco-rs/actions)

## What is serpyco-rs ?


Serpyco is a serialization library for [Python 3.10+ dataclasses](https://docs.python.org/3/library/dataclasses.html) that works just by defining your dataclasses:

```python
import dataclasses
import serpyco_rs

@dataclasses.dataclass
class Example:
    name: str
    num: int
    tags: list[str]


serializer = serpyco_rs.Serializer(Example)

result = serializer.dump(Example(name="foo", num=2, tags=["hello", "world"]))
print(result)

>> {'name': 'foo', 'num': 2, 'tags': ['hello', 'world']}
```

Inspired by [serpyco](https://pypi.org/project/serpyco/).

serpyco-rs works by analysing the dataclass fields and can recognize many types : `list`, `tuple`, `Optional`...
You can also embed other dataclasses in a definition.

The main use-case for serpyco-rs is to serialize objects for an API, but it can be helpful whenever you need to transform objects to/from builtin Python types.

## Serializing to/from bytes (codec API)

By default `dump`/`load` convert between objects and builtin Python types (`dict`, `list`, ...), leaving the JSON layer to you. Binding a `codec` makes the serializer work directly with `bytes`, skipping the intermediate `dict`:

```python
import serpyco_rs
from serpyco_rs import JSON, MSGPACK

serializer = serpyco_rs.Serializer(Example, codec=JSON)

raw = serializer.dump(Example(name="foo", num=2, tags=["hello", "world"]))
print(raw)
>> b'{"name":"foo","num":2,"tags":["hello","world"]}'

obj = serializer.load(raw)
>> Example(name='foo', num=2, tags=['hello', 'world'])

msgpack_serializer = serpyco_rs.Serializer(Example, codec=MSGPACK)
msgpack_raw = msgpack_serializer.dump(Example(name="foo", num=2, tags=["hello", "world"]))
```

- `dump(value)` returns `bytes`; `load(data)` accepts `bytes`, `bytearray`, `memoryview`, or `str`.
- The codec can also be passed per call: `serializer.dump(value, codec=JSON)` / `serializer.load(raw, codec=JSON)`. This is the way to keep both modes on a single serializer — a bound codec cannot be switched off per call (`codec=None` reads as "argument omitted"), only replaced by another format.
- Malformed input raises `DecodeError`; schema violations raise `SchemaValidationError` — the same validation as the dict-based path.
- `JSON` and `MSGPACK` are built in. MessagePack uses its native binary type for Python `bytes`;
  integer values are limited to MessagePack's standard signed/unsigned 64-bit range.
- `int`, `float`, `bool` and int-valued `Enum`/`Literal` dict keys round-trip: MessagePack writes them as
  their own value, JSON (whose keys can only be strings) as `"1"`, `"1.5"`, `"true"`, read back as the key type.

## Installation
Use pip to install:

```bash
$ pip install serpyco-rs
```

## Development

Tasks are driven by [`just`](https://github.com/casey/just) and [`uv`](https://github.com/astral-sh/uv):

```bash
$ just            # list available recipes
$ just test       # build (maturin develop) + pytest
$ just test 'tests/test_simple.py -k roundtrip'
$ just lint       # ruff format + check
$ just type-check # pyright + mypy
$ just bench      # benchmarks vs competitors
```

Release wheels are built with PGO. To reproduce that build locally:

```bash
$ rustup component add llvm-tools
$ just build-pgo
```

Run tests with Python and Rust coverage:

```bash
$ cargo install cargo-llvm-cov
$ brew install lcov  # or apt-get install lcov
$ just coverage
```

It writes `coverage/python.lcov`, `coverage/rust.lcov`, and the combined `coverage/lcov.info` report,
plus a single HTML report to `coverage/html/index.html`.


## Features

- Serialization and deserialization of dataclasses
- Validation of input data
- Very fast
- Support recursive schemas
- Generate JSON Schema Specification (Draft 2020-12)
- Support custom encoders/decoders for fields
- Support deserialization from query string parameters (MultiDict like structures) with from string coercion

## Supported field types
There is support for generic types from the standard typing module:

* Decimal
* UUID
* Time
* Date
* DateTime
* Enum
* List
* Dict
* Bytes (pass through)
* TypedDict
* Mapping (dump accepts any mapping, e.g. `MappingProxyType`; load returns `dict`)
* Sequence (dump accepts any sequence except `str`/`bytes`, e.g. `tuple`; load returns `list`)
* Tuple (fixed size `tuple[int, str]` and homogeneous `tuple[int, ...]`)
* Literal[str, int, Enum.variant, ...]
* Unions / Tagged unions
* typing.NewType
* PEP 695 (Type Parameter Syntax) - Python 3.12+

## Benchmarks

Measured with the wheel from PyPI; `just bench-report` runs `bench/compare` and refreshes the block of the platform it
runs on.

Each library parses the same documents into its own classes with the same fields: a pull request from GitHub's API
examples (22 KB), four OpenAlex works in Chinese (33 KB) and a GitHub issue (8 KB). The first two come from the set the PGO
build of serpyco-rs trains on (`bench/scenarios`). Every library validates by its own rules, and msgspec
writes MessagePack timestamps where the others write ISO strings.

### Linux x86_64

<!-- benchmarks:linux-x86_64:start -->
serpyco-rs 1.27.0 / Linux x86_64 / AMD EPYC-Genoa Processor / Python 3.15.2

<p>
<img src="bench/compare/charts/linux-x86_64/overview.svg" alt="Latency of other libraries relative to serpyco-rs" width="480" align="top">
</p>

<details>
  <summary>Charts by case</summary>

<p>
<img src="bench/compare/charts/linux-x86_64/pull-dict.svg" alt="Median latency: GitHub pull request, dict" width="400" align="top">
<img src="bench/compare/charts/linux-x86_64/pull-json.svg" alt="Median latency: GitHub pull request, JSON bytes" width="400" align="top">
<img src="bench/compare/charts/linux-x86_64/pull-messagepack.svg" alt="Median latency: GitHub pull request, MessagePack bytes" width="400" align="top">
</p>

<p>
<img src="bench/compare/charts/linux-x86_64/works-dict.svg" alt="Median latency: OpenAlex works, dict" width="400" align="top">
<img src="bench/compare/charts/linux-x86_64/works-json.svg" alt="Median latency: OpenAlex works, JSON bytes" width="400" align="top">
<img src="bench/compare/charts/linux-x86_64/works-messagepack.svg" alt="Median latency: OpenAlex works, MessagePack bytes" width="400" align="top">
</p>

<p>
<img src="bench/compare/charts/linux-x86_64/issue-dict.svg" alt="Median latency: GitHub issue, dict" width="400" align="top">
<img src="bench/compare/charts/linux-x86_64/issue-json.svg" alt="Median latency: GitHub issue, JSON bytes" width="400" align="top">
<img src="bench/compare/charts/linux-x86_64/issue-messagepack.svg" alt="Median latency: GitHub issue, MessagePack bytes" width="400" align="top">
</p>
</details>

<details>
  <summary>Tables</summary>

  #### load openalex works from bytes

  | Library           |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |-------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs_codec  |                            89.7 |                 11150.7 |                 1    |
  | msgspec           |                            64.3 |                 15550.4 |                 0.72 |
  | serpyco_rs+orjson |                           134.8 |                  7418   |                 1.5  |
  | mashumaro+orjson  |                           227.3 |                  4401.2 |                 2.53 |
  | pydantic          |                           233.3 |                  4286   |                 2.6  |

  #### load openalex works from bytes (MessagePack)

  | Library                  |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |--------------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs_codec_msgpack |                            78.7 |                 12707.7 |                 1    |
  | msgspec_msgpack          |                            56.6 |                 17669.9 |                 0.72 |
  | serpyco_rs+ormsgpack     |                           146.9 |                  6809.3 |                 1.87 |
  | mashumaro+ormsgpack      |                           238.3 |                  4197.5 |                 3.03 |

  #### load openalex works

  | Library           |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |-------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs        |                            46.4 |                 21543.2 |                 1    |
  | msgspec_struct    |                            39.1 |                 25572.8 |                 0.84 |
  | msgspec_dataclass |                            67.3 |                 14853   |                 1.45 |
  | mashumaro         |                           126.4 |                  7911.3 |                 2.72 |
  | pydantic          |                           131.9 |                  7580.5 |                 2.84 |
  | marshmallow       |                          2575.9 |                   388.2 |                55.5  |

  #### load github pull from bytes

  | Library           |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |-------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs_codec  |                            26   |                 38476.2 |                 1    |
  | msgspec           |                            20.8 |                 48025.3 |                 0.8  |
  | serpyco_rs+orjson |                            47.5 |                 21030.9 |                 1.83 |
  | pydantic          |                            61   |                 16406.3 |                 2.35 |
  | mashumaro+orjson  |                            78   |                 12814.7 |                 3    |

  #### load github pull from bytes (MessagePack)

  | Library                  |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |--------------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs_codec_msgpack |                            24   |                 41657.5 |                 1    |
  | msgspec_msgpack          |                            17.9 |                 55810.3 |                 0.75 |
  | serpyco_rs+ormsgpack     |                            46.7 |                 21388.9 |                 1.95 |
  | mashumaro+ormsgpack      |                            79.2 |                 12621.6 |                 3.3  |

  #### load github pull

  | Library           |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |-------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs        |                            15.5 |                 64528.3 |                 1    |
  | msgspec_struct    |                            11   |                 91107.6 |                 0.71 |
  | pydantic          |                            39.1 |                 25571.3 |                 2.52 |
  | mashumaro         |                            42.9 |                 23319   |                 2.77 |
  | msgspec_dataclass |                            42.9 |                 23318.7 |                 2.77 |
  | serpyco           |                           797.9 |                  1253.9 |                51.48 |
  | marshmallow       |                           817.7 |                  1223.1 |                52.76 |

  #### load github issue from bytes

  | Library           |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |-------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs_codec  |                             7.9 |                126964   |                 1    |
  | msgspec           |                             7.5 |                133642   |                 0.95 |
  | serpyco_rs+orjson |                            13.1 |                 76112   |                 1.67 |
  | mashumaro+orjson  |                            21.2 |                 47141.6 |                 2.69 |
  | pydantic          |                            21.7 |                 46034.2 |                 2.76 |

  #### load github issue from bytes (MessagePack)

  | Library                  |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |--------------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs_codec_msgpack |                             6.3 |                159226   |                 1    |
  | msgspec_msgpack          |                             5.7 |                176828   |                 0.9  |
  | serpyco_rs+ormsgpack     |                            11.3 |                 88560.9 |                 1.8  |
  | mashumaro+ormsgpack      |                            19.2 |                 52026.9 |                 3.06 |

  #### load github issue

  | Library        |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |----------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs     |                             3.3 |                305446   |                 1    |
  | msgspec_struct |                             3.2 |                307722   |                 0.99 |
  | mashumaro      |                            10.8 |                 92617.5 |                 3.3  |
  | pydantic       |                            12.3 |                 81277.6 |                 3.76 |
  | serpyco        |                           178.2 |                  5612.3 |                54.43 |
  | marshmallow    |                           280.6 |                  3563.2 |                85.73 |

  #### dump openalex works to bytes

  | Library           |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |-------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs_codec  |                            34   |                 29444.1 |                 1    |
  | msgspec           |                            27   |                 37068.8 |                 0.79 |
  | serpyco_rs+orjson |                            63.3 |                 15804.4 |                 1.86 |
  | mashumaro+orjson  |                            81.6 |                 12254.3 |                 2.4  |
  | pydantic          |                            97.5 |                 10265.2 |                 2.87 |

  #### dump openalex works to bytes (MessagePack)

  | Library                  |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |--------------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs_codec_msgpack |                            28.1 |                 35562.4 |                 1    |
  | msgspec_msgpack          |                            20.5 |                 48734.5 |                 0.73 |
  | serpyco_rs+ormsgpack     |                            70.6 |                 14156.5 |                 2.51 |
  | mashumaro+ormsgpack      |                            87.8 |                 11392.8 |                 3.12 |

  #### dump openalex works

  | Library           |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |-------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs        |                            42   |                 23836.2 |                 1    |
  | msgspec_struct    |                            39.2 |                 25538   |                 0.93 |
  | mashumaro         |                            58   |                 17254   |                 1.38 |
  | msgspec_dataclass |                            79   |                 12656   |                 1.88 |
  | pydantic          |                           112.3 |                  8905.2 |                 2.68 |
  | marshmallow       |                           869.8 |                  1149.6 |                20.73 |

  #### dump github pull to bytes

  | Library           |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |-------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs_codec  |                            12.7 |                 78794.6 |                 1    |
  | msgspec           |                            12.3 |                 81050.7 |                 0.97 |
  | serpyco_rs+orjson |                            20.4 |                 49032.6 |                 1.61 |
  | mashumaro+orjson  |                            37.2 |                 26882   |                 2.93 |
  | pydantic          |                            41.3 |                 24209.4 |                 3.25 |

  #### dump github pull to bytes (MessagePack)

  | Library                  |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |--------------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs_codec_msgpack |                            10.1 |                 99014.6 |                 1    |
  | msgspec_msgpack          |                             8.7 |                114483   |                 0.86 |
  | serpyco_rs+ormsgpack     |                            23.9 |                 41902.4 |                 2.36 |
  | mashumaro+ormsgpack      |                            40.3 |                 24802.2 |                 3.99 |

  #### dump github pull

  | Library           |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |-------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs        |                            13.4 |                 74930   |                 1    |
  | msgspec_struct    |                            14.2 |                 70220.7 |                 1.07 |
  | serpyco           |                            28.3 |                 35305.1 |                 2.12 |
  | msgspec_dataclass |                            28.4 |                 35272.7 |                 2.12 |
  | mashumaro         |                            28.9 |                 34637.3 |                 2.16 |
  | pydantic          |                            36.2 |                 27566.3 |                 2.71 |
  | marshmallow       |                           361.2 |                  2768   |                27.06 |

  #### dump github issue to bytes

  | Library           |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |-------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs_codec  |                             3.6 |                279284   |                 1    |
  | msgspec           |                             4.1 |                241422   |                 1.16 |
  | serpyco_rs+orjson |                             5.8 |                171588   |                 1.63 |
  | mashumaro+orjson  |                             8.8 |                114039   |                 2.45 |
  | pydantic          |                            16.1 |                 62173.4 |                 4.49 |

  #### dump github issue to bytes (MessagePack)

  | Library                  |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |--------------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs_codec_msgpack |                             2.4 |                  418288 |                 1    |
  | msgspec_msgpack          |                             2.8 |                  358167 |                 1.17 |
  | serpyco_rs+ormsgpack     |                             6.7 |                  149845 |                 2.79 |
  | mashumaro+ormsgpack      |                             9.8 |                  101539 |                 4.12 |

  #### dump github issue

  | Library        |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |----------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs     |                             3.2 |                313726   |                 1    |
  | msgspec_struct |                             3.9 |                257379   |                 1.22 |
  | mashumaro      |                             6   |                166376   |                 1.89 |
  | serpyco        |                             7.5 |                132706   |                 2.36 |
  | pydantic       |                            10.8 |                 92331.3 |                 3.4  |
  | marshmallow    |                           121.6 |                  8223.5 |                38.15 |
</details>
<!-- benchmarks:linux-x86_64:end -->

### macOS ARM64

<!-- benchmarks:darwin-arm64:start -->
serpyco-rs 1.27.0 / Darwin arm64 / Apple M4 Max / Python 3.15.2

<p>
<img src="bench/compare/charts/darwin-arm64/overview.svg" alt="Latency of other libraries relative to serpyco-rs" width="480" align="top">
</p>

<details>
  <summary>Charts by case</summary>

<p>
<img src="bench/compare/charts/darwin-arm64/pull-dict.svg" alt="Median latency: GitHub pull request, dict" width="400" align="top">
<img src="bench/compare/charts/darwin-arm64/pull-json.svg" alt="Median latency: GitHub pull request, JSON bytes" width="400" align="top">
<img src="bench/compare/charts/darwin-arm64/pull-messagepack.svg" alt="Median latency: GitHub pull request, MessagePack bytes" width="400" align="top">
</p>

<p>
<img src="bench/compare/charts/darwin-arm64/works-dict.svg" alt="Median latency: OpenAlex works, dict" width="400" align="top">
<img src="bench/compare/charts/darwin-arm64/works-json.svg" alt="Median latency: OpenAlex works, JSON bytes" width="400" align="top">
<img src="bench/compare/charts/darwin-arm64/works-messagepack.svg" alt="Median latency: OpenAlex works, MessagePack bytes" width="400" align="top">
</p>

<p>
<img src="bench/compare/charts/darwin-arm64/issue-dict.svg" alt="Median latency: GitHub issue, dict" width="400" align="top">
<img src="bench/compare/charts/darwin-arm64/issue-json.svg" alt="Median latency: GitHub issue, JSON bytes" width="400" align="top">
<img src="bench/compare/charts/darwin-arm64/issue-messagepack.svg" alt="Median latency: GitHub issue, MessagePack bytes" width="400" align="top">
</p>
</details>

<details>
  <summary>Tables</summary>

  #### load openalex works from bytes

  | Library           |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |-------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs_codec  |                            54.4 |                 18326.1 |                 1    |
  | msgspec           |                            40.7 |                 24483.8 |                 0.75 |
  | serpyco_rs+orjson |                            79.6 |                 12565.8 |                 1.46 |
  | pydantic          |                           110.1 |                  9077.7 |                 2.02 |
  | mashumaro+orjson  |                           122.4 |                  8147.9 |                 2.25 |

  #### load openalex works from bytes (MessagePack)

  | Library                  |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |--------------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs_codec_msgpack |                            48.6 |                 20565   |                 1    |
  | msgspec_msgpack          |                            34.1 |                 29315.3 |                 0.7  |
  | serpyco_rs+ormsgpack     |                            80.2 |                 12466.5 |                 1.65 |
  | mashumaro+ormsgpack      |                           124.8 |                  8007.6 |                 2.57 |

  #### load openalex works

  | Library           |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |-------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs        |                            31   |                 32136.3 |                 1    |
  | msgspec_struct    |                            26.5 |                 37817.3 |                 0.86 |
  | msgspec_dataclass |                            46.7 |                 21436.5 |                 1.51 |
  | mashumaro         |                            74.7 |                 13257.1 |                 2.41 |
  | pydantic          |                            79.6 |                 12570.2 |                 2.57 |
  | marshmallow       |                          1364.6 |                   731.9 |                43.99 |

  #### load github pull from bytes

  | Library           |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |-------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs_codec  |                            16.6 |                 59934.6 |                 1    |
  | msgspec           |                            13.4 |                 74917.3 |                 0.8  |
  | serpyco_rs+orjson |                            29.6 |                 33775.4 |                 1.78 |
  | pydantic          |                            35.5 |                 28144.8 |                 2.14 |
  | mashumaro+orjson  |                            47.7 |                 20939.2 |                 2.87 |

  #### load github pull from bytes (MessagePack)

  | Library                  |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |--------------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs_codec_msgpack |                            15.2 |                 65938.9 |                 1    |
  | msgspec_msgpack          |                            10.9 |                 92080   |                 0.72 |
  | serpyco_rs+ormsgpack     |                            30.9 |                 32680.3 |                 2.04 |
  | mashumaro+ormsgpack      |                            46.8 |                 21336.4 |                 3.09 |

  #### load github pull

  | Library           |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |-------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs        |                             9.7 |                103515   |                 1    |
  | msgspec_struct    |                             6.6 |                150960   |                 0.68 |
  | pydantic          |                            25.2 |                 39389.5 |                 2.6  |
  | mashumaro         |                            26   |                 38519.8 |                 2.68 |
  | msgspec_dataclass |                            29   |                 34349   |                 3    |
  | marshmallow       |                           428.9 |                  2331.6 |                44.36 |
  | serpyco           |                           515.6 |                  1937.9 |                53.32 |

  #### load github issue from bytes

  | Library           |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |-------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs_codec  |                             5.1 |                196432   |                 1    |
  | msgspec           |                             5.2 |                192676   |                 1.01 |
  | serpyco_rs+orjson |                             8.2 |                122655   |                 1.6  |
  | mashumaro+orjson  |                            12.2 |                 81947.3 |                 2.39 |
  | pydantic          |                            13.4 |                 74536.5 |                 2.62 |

  #### load github issue from bytes (MessagePack)

  | Library                  |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |--------------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs_codec_msgpack |                             3.7 |                270407   |                 1    |
  | msgspec_msgpack          |                             3.5 |                286674   |                 0.95 |
  | serpyco_rs+ormsgpack     |                             7.6 |                131604   |                 2.06 |
  | mashumaro+ormsgpack      |                            11.7 |                 85481.3 |                 3.17 |

  #### load github issue

  | Library        |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |----------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs     |                             1.9 |                531985   |                 1    |
  | msgspec_struct |                             2   |                511416   |                 1.04 |
  | mashumaro      |                             5.8 |                173040   |                 3.08 |
  | pydantic       |                             7.5 |                134310   |                 3.97 |
  | serpyco        |                           135.9 |                  7364.7 |                72.28 |
  | marshmallow    |                           149.6 |                  6679.8 |                79.61 |

  #### dump openalex works to bytes

  | Library           |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |-------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs_codec  |                            22   |                 44863   |                 1    |
  | msgspec           |                            18   |                 55456.6 |                 0.82 |
  | serpyco_rs+orjson |                            45   |                 22055.6 |                 2.04 |
  | mashumaro+orjson  |                            52.8 |                 18902   |                 2.39 |
  | pydantic          |                            54.5 |                 18330.3 |                 2.47 |

  #### dump openalex works to bytes (MessagePack)

  | Library                  |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |--------------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs_codec_msgpack |                            19.2 |                 51899.3 |                 1    |
  | msgspec_msgpack          |                            15.7 |                 63979.6 |                 0.82 |
  | serpyco_rs+ormsgpack     |                            46.6 |                 21422.3 |                 2.43 |
  | mashumaro+ormsgpack      |                            53.6 |                 18626.6 |                 2.79 |

  #### dump openalex works

  | Library           |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |-------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs        |                            29.8 |                 33570.2 |                 1    |
  | msgspec_struct    |                            24.5 |                 40953.7 |                 0.82 |
  | mashumaro         |                            35.7 |                 27998.1 |                 1.2  |
  | msgspec_dataclass |                            49.3 |                 20267.6 |                 1.66 |
  | pydantic          |                            59.7 |                 16745.6 |                 2    |
  | marshmallow       |                           495.1 |                  2020.3 |                16.63 |

  #### dump github pull to bytes

  | Library           |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |-------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs_codec  |                             7.3 |                136591   |                 1    |
  | msgspec           |                             7.9 |                128603   |                 1.08 |
  | serpyco_rs+orjson |                            15.3 |                 65374.5 |                 2.1  |
  | pydantic          |                            23.5 |                 42385.7 |                 3.23 |
  | mashumaro+orjson  |                            25   |                 39880.6 |                 3.42 |

  #### dump github pull to bytes (MessagePack)

  | Library                  |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |--------------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs_codec_msgpack |                             7   |                141600   |                 1    |
  | msgspec_msgpack          |                             7   |                143419   |                 1    |
  | serpyco_rs+ormsgpack     |                            17   |                 58828.1 |                 2.42 |
  | mashumaro+ormsgpack      |                            26.3 |                 38070.2 |                 3.75 |

  #### dump github pull

  | Library           |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |-------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs        |                             8.7 |                114230   |                 1    |
  | msgspec_struct    |                             8.1 |                124075   |                 0.93 |
  | msgspec_dataclass |                            16.9 |                 59012.1 |                 1.94 |
  | mashumaro         |                            17.8 |                 56213.1 |                 2.04 |
  | serpyco           |                            18.1 |                 55109.5 |                 2.08 |
  | pydantic          |                            20.2 |                 49041.1 |                 2.32 |
  | marshmallow       |                           211.2 |                  4730.4 |                24.26 |

  #### dump github issue to bytes

  | Library           |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |-------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs_codec  |                             1.7 |                  593564 |                 1    |
  | msgspec           |                             2.6 |                  381309 |                 1.56 |
  | serpyco_rs+orjson |                             4.1 |                  242882 |                 2.44 |
  | mashumaro+orjson  |                             6   |                  165945 |                 3.57 |
  | pydantic          |                             8.8 |                  113625 |                 5.22 |

  #### dump github issue to bytes (MessagePack)

  | Library                  |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |--------------------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs_codec_msgpack |                             1.6 |                  631621 |                 1    |
  | msgspec_msgpack          |                             2.2 |                  452740 |                 1.4  |
  | serpyco_rs+ormsgpack     |                             4.4 |                  227392 |                 2.79 |
  | mashumaro+ormsgpack      |                             6.2 |                  161263 |                 3.93 |

  #### dump github issue

  | Library        |   Median latency (microseconds) |   Operations per second |   Relative (latency) |
  |----------------|---------------------------------|-------------------------|----------------------|
  | serpyco_rs     |                             2   |                501700   |                 1    |
  | msgspec_struct |                             2.2 |                446781   |                 1.12 |
  | mashumaro      |                             3.8 |                265503   |                 1.89 |
  | serpyco        |                             4.7 |                215639   |                 2.33 |
  | pydantic       |                             5.8 |                171517   |                 2.92 |
  | marshmallow    |                            71.7 |                 13945.3 |                35.95 |
</details>
<!-- benchmarks:darwin-arm64:end -->


## Supported annotations

`serpyco-rs` supports changing load/dump behavior with `typing.Annotated`.

Currently available:
* Alias
* FieldFormat (CamelCase / NoFormat)
* NoneFormat (OmitNone / KeepNone)
* Discriminator
* Min / Max
* MinLength / MaxLength
* Pattern
* CustomEncoder
* post_load
* NoneAsDefaultForOptional (ForceDefaultForOptional)
* Flatten
* JsonSchemaExtension


### Alias
`Alias` is needed to override the field name in the structure used for `load` / `dump`.

```python
from dataclasses import dataclass
from typing import Annotated
from serpyco_rs import Serializer
from serpyco_rs.metadata import Alias

@dataclass
class A:
    foo: Annotated[int, Alias('bar')]

ser = Serializer(A)

print(ser.load({'bar': 1}))
>> A(foo=1)

print(ser.dump(A(foo=1)))
>> {'bar': 1}
```

### FieldFormat
Used to have response bodies in camelCase while keeping your python code in snake_case.

```python
from dataclasses import dataclass
from typing import Annotated
from serpyco_rs import Serializer
from serpyco_rs.metadata import CamelCase, NoFormat

@dataclass
class B:
    buz_filed: str

@dataclass
class A:
    foo_filed: int
    bar_filed: Annotated[B, NoFormat]

ser = Serializer(Annotated[A, CamelCase])  # or ser = Serializer(A, camelcase_fields=True)

print(ser.dump(A(foo_filed=1, bar_filed=B(buz_filed='123'))))
>> {'fooFiled': 1, 'barFiled': {'buz_filed': '123'}}

print(ser.load({'fooFiled': 1, 'barFiled': {'buz_filed': '123'}}))
>> A(foo_filed=1, bar_filed=B(buz_filed='123'))
```

### NoneFormat
Via `OmitNone` we can drop None values for non required fields in the serialized dicts

```python
from dataclasses import dataclass
from serpyco_rs import Serializer

@dataclass
class A:
    required_val: bool | None
    optional_val: bool | None = None

ser = Serializer(A, omit_none=True) # or Serializer(Annotated[A, OmitNone])

print(ser.dump(A(required_val=None, optional_val=None)))
>>> {'required_val': None}
```

### Unions

`serpyco-rs` supports unions of types.

```python
from dataclasses import dataclass
from serpyco_rs import Serializer

@dataclass
class Foo:
    val: int

ser = Serializer(Foo | int)

print(ser.load({'val': 1}))
>> Foo(val=1)
print(ser.load(1))
>> 1
```

But performance of unions is worse than for single dataclasses. Because we need to check all possible types in the union.
For better performance, you can use [Tagged unions](#tagged-unions).


### Tagged unions

Supports tagged joins with discriminator field.

All classes in the union must be dataclasses or attrs with discriminator field `Literal[str]` or `Literal[Enum.variant]`.

**The discriminator field is always mandatory.**

```python
from typing import Annotated, Literal
from dataclasses import dataclass
from serpyco_rs import Serializer
from serpyco_rs.metadata import Discriminator

@dataclass
class Foo:
    type: Literal['foo']
    value: int

@dataclass(kw_only=True)
class Bar:
    type: Literal['bar'] = 'bar'
    value: str

ser = Serializer(list[Annotated[Foo | Bar, Discriminator('type')]])

print(ser.load([{'type': 'foo', 'value': 1}, {'type': 'bar', 'value': 'buz'}]))
>>> [Foo(type='foo', value=1), Bar(type='bar', value='buz')]
```

### Min / Max

Supported for `int` / `float` / `Decimal` types and only for validation on load.

By default, bounds are **inclusive** (matching JSON Schema `minimum`/`maximum` semantics). Use `inclusive=False` for exclusive bounds (`exclusiveMinimum`/`exclusiveMaximum`).

```python
from typing import Annotated
from serpyco_rs import Serializer
from serpyco_rs.metadata import Min, Max

# Inclusive (default): 1 <= value <= 10
ser = Serializer(Annotated[int, Min(1), Max(10)])
ser.load(1)   # OK
ser.load(10)  # OK
ser.load(123)
>> SchemaValidationError: [ErrorItem(message='123 is greater than the maximum of 10', instance_path='')]

# Exclusive: 0 < value < 100
ser = Serializer(Annotated[float, Min(0, inclusive=False), Max(100, inclusive=False)])
ser.load(0.0)
>> SchemaValidationError: [ErrorItem(message='0 is less than the minimum of 0', instance_path='')]
```

### MinLength / MaxLength
`MinLength` / `MaxLength` can be used to restrict the length of loaded strings, lists or dicts (number of items / keys). Bounds are **inclusive**.

```python
from typing import Annotated
from serpyco_rs import Serializer
from serpyco_rs.metadata import MinLength

ser = Serializer(Annotated[str, MinLength(5)])
ser.load("hello")  # OK (exactly 5 characters)

ser.load("1234")
>> SchemaValidationError: [ErrorItem(message='"1234" is shorter than 5 characters', instance_path='')]
```

### Pattern
`Pattern` restricts a loaded `str` to values matching a regular expression. The regex is ECMA-262 (JavaScript), the dialect JSON Schema `pattern` uses, so a value passes `load` exactly when it passes a JS validator reading the generated schema: `$` is the end of the string (no trailing `\n` allowed), lookaround and `\p{...}` work, Python-only syntax such as `\Z` or `(?P<name>...)` does not. The match is unanchored, so add `^` / `$` to match the whole string. An invalid regex raises `ValueError` when the `Serializer` is created.

`Pattern` is accepted only on `str`: for optionals write `Annotated[str, Pattern(...)] | None`.

```python
from typing import Annotated
from serpyco_rs import Serializer
from serpyco_rs.metadata import Pattern

ser = Serializer(Annotated[str, Pattern('^[a-z]+$')])
ser.load("abc")  # OK

ser.load("abc1")
>> SchemaValidationError: [ErrorItem(message='"abc1" does not match "^[a-z]+$"', instance_path='')]
```

Error messages show the offending value. When the input may carry secrets, pass `hide_input_in_errors=True`: messages
then name it `value`, and keep the path, bounds and pattern. Messages raised by your own callbacks are passed through as
they are, and a dict key stays in `instance_path`.

```python
ser = Serializer(Annotated[str, Pattern('^tok_[a-z0-9]+$')], hide_input_in_errors=True)
ser.load("s3cr3t")
>> SchemaValidationError: [ErrorItem(message='value does not match "^tok_[a-z0-9]+$"', instance_path='')]
```

### NoneAsDefaultForOptional
`ForceDefaultForOptional` / `KeepDefaultForOptional` can be used to set None as default value for optional (nullable) fields.

```python
from dataclasses import dataclass
from serpyco_rs import Serializer


@dataclass
class Foo:
    val: int                 # not nullable + required
    val1: int | None         # nullable + required
    val2: int | None = None  # nullable + not required

ser_force_default = Serializer(Foo, force_default_for_optional=True)  # or Serializer(Annotated[Foo, ForceDefaultForOptional])
ser = Serializer(Foo)

# all fields except val are optional and nullable
assert ser_force_default.load({'val': 1}) == Foo(val=1, val1=None, val2=None)

# val1 field is required and nullable and val1 should be present in the dict
ser.load({'val': 1})
>> SchemaValidationError: [ErrorItem(message='"val1" is a required property', instance_path='')]
```

### Flatten

`Flatten` allows you to flatten nested structures into the parent structure, similar to serde's `flatten` attribute in Rust.

```python
from dataclasses import dataclass
from typing import Annotated, Any
from serpyco_rs import Serializer
from serpyco_rs.metadata import Flatten

@dataclass
class Address:
    street: str
    city: str

@dataclass
class Person:
    name: str
    address: Annotated[Address, Flatten]        # Flatten struct fields
    extra: Annotated[dict[str, Any], Flatten]   # Collect additional properties

ser = Serializer(Person)

person = Person(
    name="John",
    address=Address(street="123 Main St", city="New York"),
    extra={"phone": "555-1234"}
)

# Serialization flattens all nested fields
result = ser.dump(person)
>> {'name': 'John', 'street': '123 Main St', 'city': 'New York', 'phone': '555-1234'}

# Deserialization reconstructs nested structures and collects extra fields
loaded = ser.load({'name': 'Jane', 'street': '456 Oak Ave', 'city': 'LA', 'email': 'jane@example.com'})
>> Person(name='Jane', address=Address(street='456 Oak Ave', city='LA'), extra={'email': 'jane@example.com'})
```

**Validation Rules:**
- Only one dict flatten field per dataclass/TypedDict
- No field name conflicts between regular and struct flatten fields (use `Alias` to resolve)
- Only dataclass, TypedDict, and dict types can be flattened

**JSON Schema:** Flattened struct fields appear as top-level properties; objects with dict flatten have `additionalProperties: true`

#### Forbidding Extra Properties

Use `dict[str, Never]` with `Flatten` to forbid any additional properties not defined in the schema:

```python
from dataclasses import dataclass
from typing import Annotated, Never
from serpyco_rs import Serializer
from serpyco_rs.metadata import Flatten

@dataclass
class StrictPerson:
    name: str
    age: int
    _: Annotated[dict[str, Never], Flatten]  # Forbid extra properties

ser = Serializer(StrictPerson)

# Valid data loads successfully
ser.load({'name': 'John', 'age': 30})
>> StrictPerson(name='John', age=30, _={})

# Extra properties cause validation error
ser.load({'name': 'John', 'age': 30, 'extra': 'field'})
>> SchemaValidationError: [ErrorItem(message='"field" is not of type "Never (no value allowed)"', instance_path='extra')]

# JSON Schema has additionalProperties: false
ser.get_json_schema()
>> {..., 'additionalProperties': False, ...}
```


### JsonSchemaExtension

`JsonSchemaExtension` allows attaching arbitrary extension fields to the generated JSON Schema via `Annotated`. Multiple extensions on the same type are merged automatically.

```python
from dataclasses import dataclass
from typing import Annotated
from serpyco_rs import Serializer
from serpyco_rs.metadata import JsonSchemaExtension

@dataclass
class User:
    email: Annotated[str, JsonSchemaExtension({"x-custom-tag": "pii"})]
    name: str

ser = Serializer(User)
schema = ser.get_json_schema()
# schema["components"]["schemas"]["User"]["properties"]["email"]["x-custom-tag"] == "pii"
```

Extensions only affect JSON Schema output — serialization and deserialization behavior is unchanged.

### Custom encoders for fields

You can provide CustomEncoder with `serialize` and `deserialize` functions, or `serialize_with` and `deserialize_with` annotations.

```python
from typing import Annotated
from dataclasses import dataclass
from serpyco_rs import Serializer
from serpyco_rs.metadata import CustomEncoder

@dataclass
class Foo:
    val: Annotated[str, CustomEncoder[str, str](serialize=str.upper, deserialize=str.lower)]

ser = Serializer(Foo)
val = ser.dump(Foo(val='bar'))
>> {'val': 'BAR'}
assert ser.load(val) == Foo(val='bar')
```

**Note:** `CustomEncoder` has no effect to validation and JSON Schema generation.

An exception raised by a custom `serialize`/`deserialize` function becomes an `ErrorItem`. A `ValueError` (including
`serpyco_rs.ValidationError`) gives its text as the message; other exceptions are prefixed with their class name
(e.g. `"TypeError: ..."`). A `SchemaValidationError` (e.g. from a nested `Serializer.load`) keeps its errors, reported under
the field's path.

### post_load

`post_load(func)` runs `func` on a value after it is loaded as usual (type check and constraints included).
Raise from `func` to reject the value: the exception becomes a `SchemaValidationError` at that value's path, with
the message built as for custom functions above (a `ValueError` gives just its text).

```python
from dataclasses import dataclass
from typing import Annotated
from serpyco_rs import Serializer
from serpyco_rs.metadata import MinLength, post_load

def unique(items: list[str]) -> list[str]:
    if len(set(items)) != len(items):
        raise ValueError('items must be unique')
    return items

@dataclass
class Order:
    tags: Annotated[list[str], MinLength(1), post_load(unique)]

ser = Serializer(Order)
ser.load({'tags': ['a', 'b']})
>> Order(tags=['a', 'b'])
ser.load({'tags': ['a', 'a']})
>> SchemaValidationError(errors=[ErrorItem(message='items must be unique', instance_path='tags')])
```

The return value of `func` replaces the loaded value, so `func` can also normalise it.
A function that only checks must return its argument.

```python
ser = Serializer(Annotated[str, post_load(str.strip)])
ser.load('  a ')
>> 'a'
```

- Applies to load only (dict, JSON and MessagePack), not dump, and does not change the JSON Schema.
- Combined with `deserialize_with`, `func` receives the value the custom deserializer produced.
- Only one `post_load` per annotation: a second one in the same `Annotated` replaces the first.

### Bytes fields

`serpyco-rs` can loads bytes fields as is (without base64 encoding and validation).

```python
from dataclasses import dataclass
from serpyco_rs import Serializer

@dataclass
class Foo:
    val: bytes

ser = Serializer(Foo)
ser.load({'val': b'123'}) == Foo(val=b'123')
```


## PEP 695 Support

`serpyco-rs` supports the type parameter syntax from PEP 695, which was introduced in Python 3.12. This allows you to use a more concise and readable syntax for generic types.

### Generic Dataclasses

```python
from dataclasses import dataclass
from serpyco_rs import Serializer

@dataclass
class Container[T]:
    value: T
    items: list[T]

# Usage with concrete type
ser = Serializer(Container[int])

result = ser.dump(Container(value=42, items=[1, 2, 3]))
print(result)
>> {'value': 42, 'items': [1, 2, 3]}

loaded = ser.load({'value': 42, 'items': [1, 2, 3]})
print(loaded)
>> Container(value=42, items=[1, 2, 3])
```

### Type Aliases

```python
from dataclasses import dataclass
from serpyco_rs import Serializer

# New type alias syntax from PEP 695
type StrList = list[str]
type StrKeyDict[T] = dict[str, T]

@dataclass
class Data:
    names: StrList
    values: StrKeyDict[int]

ser = Serializer(Data)

result = ser.dump(Data(names=['alice', 'bob'], values={'a': 1, 'b': 2}))
print(result)
>> {'names': ['alice', 'bob'], 'values': {'a': 1, 'b': 2}}
```


## Getting JSON Schema

`serpyco-rs` can generate JSON Schema for your dataclasses (Draft 2020-12).

```python
from dataclasses import dataclass
from serpyco_rs import Serializer

@dataclass
class A:
    """Description of A"""
    foo: int
    bar: str

ser = Serializer(A)

print(ser.get_json_schema())
>> {
    '$schema': 'https://json-schema.org/draft/2020-12/schema',
    '$ref': '#/components/schemas/A',
    'components': {
        'schemas': {
            'A': {
                'properties': {
                    'foo': {'type': 'integer'},
                    'bar': {'type': 'string'}
                },
                'required': ['foo', 'bar'],
                'type': 'object',
                'description': 'Description of A'
            }
        }
    }
}
```

Also, you can configure the schema generation via `JsonSchemaBuilder`.


```python
from dataclasses import dataclass
from serpyco_rs import Serializer, JsonSchemaBuilder

@dataclass
class A:
    foo: int
    bar: str

ser = Serializer(A)

builder = JsonSchemaBuilder(
  add_dialect_uri=False,
  ref_prefix='#/definitions',
)

print(builder.build(ser))
>> {'$ref': '#/definitions/__main__.A'}

print(builder.get_definitions())
>> {
  "__main__.A": {
    "properties": {
      "foo": {
        "type": "integer"
      },
      "bar": {
        "type": "string"
      }
    },
    "required": [
      "foo",
      "bar"
    ],
    "type": "object"
  }
}
```

## Query string deserialization

`serpyco-rs` can deserialize query string parameters (MultiDict like structures) with from string coercion.

```python

from dataclasses import dataclass
from urllib.parse import parse_qsl

from serpyco_rs import Serializer
from multidict import MultiDict

@dataclass
class A:
    foo: int
    bar: str

ser = Serializer(A)

print(ser.load_query_params(MultiDict(parse_qsl('foo=1&bar=2'))))
>> A(foo=1, bar='2')
```

## Custom Type Support

In `serpyco-rs`, you can add support for your own types by using the `custom_type_resolver` parameter and the `CustomType` class. This allows you to define how your custom types should be serialized and deserialized.

### CustomType

The `CustomType` class is a way to define how a custom type should be serialized and deserialized. It is a generic class that takes two type parameters: the type of the object to be serialized/deserialized and the type of the serialized/deserialized object.

Here is an example of a `CustomType` for `IPv4Address`:

```python
from serpyco_rs import CustomType
from ipaddress import IPv4Address, AddressValueError

class IPv4AddressType(CustomType[IPv4Address, str]):
    def serialize(self, obj: IPv4Address) -> str:
        return str(obj)

    def deserialize(self, data: str) -> IPv4Address:
        try:
            return IPv4Address(data)
        except AddressValueError:
            raise ValueError(f"Invalid IPv4 address: {data}")

    def get_json_schema(self) -> dict:
        return {"type": "string", "format": "ipv4"}
```

In this example, `IPv4AddressType` is a `CustomType` that serializes `IPv4Address` objects to strings and deserializes strings to `IPv4Address` objects. The `get_json_schema` method returns the JSON schema for the custom type.

### custom_type_resolver

The `custom_type_resolver` is a function that takes a type as input and returns an instance of `CustomType` if the type is supported, or `None` otherwise. This function is passed to the `Serializer` constructor.

Here is an example of a `custom_type_resolver` that supports `IPv4Address`:

```python
def custom_type_resolver(t: type) -> CustomType | None
    if t is IPv4Address:
        return IPv4AddressType()
    return None

ser = Serializer(MyDataclass, custom_type_resolver=custom_type_resolver)
```

In this example, the `custom_type_resolver` function checks if the type is `IPv4Address` and returns an instance of `IPv4AddressType` if it is. Otherwise, it returns `None`. This function is then passed to the `Serializer` constructor, which uses it to handle `IPv4Address` fields in the dataclass.

### Full Example

```python
from dataclasses import dataclass
from ipaddress import IPv4Address
from serpyco_rs import Serializer, CustomType

# Define custom type for IPv4Address
class IPv4AddressType(CustomType[IPv4Address, str]):
    def serialize(self, value: IPv4Address) -> str:
        return str(value)

    def deserialize(self, value: str) -> IPv4Address:
        return IPv4Address(value)

    def get_json_schema(self):
        return {
            'type': 'string',
            'format': 'ipv4',
        }

# Defining custom_type_resolver
def custom_type_resolver(t: type) -> CustomType | None:
    if t is IPv4Address:
        return IPv4AddressType()
    return None

@dataclass
class Data:
    ip: IPv4Address

# Use custom_type_resolver in Serializer
serializer = Serializer(Data, custom_type_resolver=custom_type_resolver)

# Example usage
data = Data(ip=IPv4Address('1.1.1.1'))
serialized_data = serializer.dump(data)  # {'ip': '1.1.1.1'}
deserialized_data = serializer.load(serialized_data)  # Data(ip=IPv4Address('1.1.1.1'))
```

## Date and time formats

`serpyco-rs` parses and emits `datetime.datetime`, `datetime.date`, and `datetime.time` using the
[RFC 3339](https://www.rfc-editor.org/rfc/rfc3339) profile of ISO 8601 (via the
[`speedate`](https://crates.io/crates/speedate) crate). Strings shorter or longer than RFC 3339
(e.g. Python's `isoformat()` with a space separator, or trailing nanoseconds) are accepted with
the rules below; output is always RFC 3339.

### `datetime.datetime`

**Load** accepts a string in the form `YYYY-MM-DDTHH:MM:SS[.ffffff][Z|±HH:MM]`:

| Input                                | Result                                                            |
|--------------------------------------|-------------------------------------------------------------------|
| `2022-10-10T14:23:43`                | naive `datetime(2022, 10, 10, 14, 23, 43)`                        |
| `2022-10-10T14:23:43.123456`         | naive with microseconds                                           |
| `2022-10-10T14:23:43Z`               | aware, `tzinfo=UTC`                                               |
| `2022-10-10T14:23:43+01:00`          | aware, fixed offset `+01:00`                                      |
| `2024-04-02T12:21:53.725421224`      | sub-microsecond digits are **truncated** to microseconds (`725421`) |

**Dump** produces an RFC 3339 string. Aware datetimes are written with an explicit `Z` or `±HH:MM`
offset; naive datetimes are written without one. Pass `Serializer(datetime, naive_datetime_to_utc=True)`
to force naive datetimes to be emitted as UTC (`...Z`).

### `datetime.date`

**Load** accepts `YYYY-MM-DD`. **Dump** produces `YYYY-MM-DD`. Dumping a `datetime` into a `date`
field drops the time component:

```python
Serializer(date).load('2022-10-14')                  # date(2022, 10, 14)
Serializer(date).dump(datetime(2022, 10, 13, 12, 34, 56))  # '2022-10-13'
```

### `datetime.time`

**Load** accepts `HH:MM`, `HH:MM:SS`, `HH:MM:SS.ffffff`, optionally followed by `Z` or `±HH:MM`:

| Input                       | Result                                                |
|-----------------------------|-------------------------------------------------------|
| `12:34`                     | `time(12, 34)`                                        |
| `12:34:56`                  | `time(12, 34, 56)`                                    |
| `12:34:56.000078`           | `time(12, 34, 56, 78)`                                |
| `12:34:57.000095987`        | sub-microsecond digits truncated (`microsecond=95`)   |
| `12:34:56.000078+03:00`     | aware time with fixed `+03:00` offset                 |

**Dump** produces `HH:MM:SS` (or `HH:MM:SS.ffffff` when microseconds are non-zero), with `Z` /
`±HH:MM` appended for aware times.
