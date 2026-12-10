"""Parse callgrind `.out` files written by `codspeed run --mode simulation`."""

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path


_BENCH_PREFIX = 'Client Request: '
_METADATA_PREFIX = 'Client Request: Metadata:'


@dataclass(frozen=True)
class Counts:
    ir: int
    ct: int


class ProfileError(Exception):
    pass


def _parse_file(path: Path) -> dict[str, Counts]:
    found: dict[str, Counts] = {}
    trigger = ''
    columns: list[str] = []
    for line in path.read_text().splitlines():
        if line.startswith('part:'):
            trigger = ''
        elif line.startswith('desc: Trigger: '):
            trigger = line[len('desc: Trigger: ') :].strip()
        elif line.startswith('events:'):
            columns = line.split()[1:]
        elif line.startswith('totals:'):
            if not trigger.startswith(_BENCH_PREFIX) or trigger.startswith(_METADATA_PREFIX):
                continue
            name = trigger[len(_BENCH_PREFIX) :]
            try:
                values = dict(zip(columns, (int(v) for v in line.split()[1:]), strict=True))
                ir, ct = values['Ir'], values['Ct']
            except (ValueError, KeyError) as e:
                raise ProfileError(f'benchmark {name!r} in {path}: malformed events/totals ({e!r})') from e
            if name in found:
                raise ProfileError(f'duplicate benchmark {name!r} in {path}')
            if ir == 0 or ct == 0:
                raise ProfileError(f'benchmark {name!r} has Ir or Ct == 0 in {path}')
            found[name] = Counts(ir=ir, ct=ct)
    return found


def parse_profile_dirs(dirs: Iterable[Path]) -> dict[str, Counts]:
    """Map pytest node id to counts across all `.out` files in `dirs`."""
    files = [f for d in dirs for f in sorted(Path(d).glob('*.out'))]
    if not files:
        raise ProfileError('no .out files found')
    result: dict[str, Counts] = {}
    for f in files:
        for name, counts in _parse_file(f).items():
            if name in result:
                raise ProfileError(f'duplicate benchmark {name!r} (also in {f})')
            result[name] = counts
    if not result:
        raise ProfileError('no benchmarks found in .out files')
    return result
