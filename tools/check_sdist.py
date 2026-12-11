import sys
import tarfile
from pathlib import Path


FORBIDDEN_PREFIXES = ('bench/scenarios/',)
FORBIDDEN_FILES = ('bench/test_scenarios.py', 'tests/test_bench_scenarios.py')
REQUIRED_FILES = ('Cargo.toml', 'pyproject.toml')


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print('usage: check_sdist.py <sdist.tar.gz>', file=sys.stderr)
        return 2
    path = Path(argv[0])
    with tarfile.open(path) as tar:
        # Members are `<name>-<version>/<path>`; drop the top-level directory.
        rels = [m.name.split('/', 1)[1] for m in tar.getmembers() if '/' in m.name]
    bad = [r for r in rels if r.startswith(FORBIDDEN_PREFIXES) or r in FORBIDDEN_FILES]
    missing = [r for r in REQUIRED_FILES if r not in rels]
    print(f'{path.name}: {path.stat().st_size} bytes, {len(rels)} entries')
    for r in bad:
        print(f'forbidden in sdist: {r}')
    for r in missing:
        print(f'missing from sdist: {r}')
    return 1 if bad or missing else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
