"""Check that PGO training gives a profile count to every method of every encoder (issue #313).

LLVM inlines small callees before instrumenting, so a method may have no profile record at all:
it is reported as pre-inlined (covered by its caller). A record with a zero count fails.

Run: `python tools/pgo_audit.py [--profdata FILE]`; without --profdata it builds an instrumented
extension into the active venv, runs the training and merges the raw profile.
"""

import argparse
import os
import re
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
ENCODERS_RS = ROOT / 'src' / 'serializer' / 'encoders.rs'
METHODS = ('load', 'dump', 'load_format', 'dump_format')
# Never constructed by serializers built from real types, but trained by an explicit loop.
EXEMPT: set[str] = set()

_IMPL = re.compile(r'^impl(?:<[^{]*?>)?\s+Encoder\s+for\s+(\w+)[^{]*\{', re.MULTILINE)
_FN = re.compile(r'\bfn\s+(load_format|dump_format|load|dump)\b')


def encoder_methods(src: str) -> dict[str, set[str]]:
    result: dict[str, set[str]] = {}
    for m in _IMPL.finditer(src):
        depth, i = 1, m.end()
        while depth:
            c = src[i]
            depth += (c == '{') - (c == '}')
            i += 1
        body = src[m.end() : i - 1]
        result[m.group(1)] = {
            f.group(1) for f in _FN.finditer(body) if body.count('{', 0, f.start()) == body.count('}', 0, f.start())
        }
    return result


# Rust v0 mangling (the default of current stable rustc): `<type>NtB<ref>_7Encoder<len><method>`.
_V0_MARKER = re.compile(r'(?:NtNtB[0-9A-Za-z]*_8encoders|NtB[0-9A-Za-z]*_)7Encoder(\d+)')
_V0_CHECKED = re.compile(r'INtB[0-9A-Za-z]*_7Checked')
_DIGITS = re.compile(r'\d+')
# Generic helpers monomorphized over a scalar encoder, whose methods get inlined into them.
_HELPERS = {
    'array_dump_items': 'dump',
    'array_load_items': 'load',
    'array_dump_format_items': 'dump_format',
    'array_load_format_items': 'load_format',
    'dict_load_format_entries': 'load_format',
}
_V0_HELPER = re.compile(r'^_RINv\w*?8encoders(\d+)([a-z_]+)NtB[0-9A-Za-z]*_(\d+)([A-Za-z]+)E')


def _last_ident(prefix: str) -> str | None:
    found = None
    for m in _DIGITS.finditer(prefix):
        n = int(m.group())
        if n and m.end() + n == len(prefix):
            found = prefix[m.end() :]
    return found


def classify(symbol: str) -> tuple[list[str], str] | None:
    """`([Type, ...], method)` for a serpyco `Encoder` trait method symbol, None for any other symbol.

    `X::m` is also credited by `Checked<X>::m` and by the `array_*_items::<X>` helpers: rustc inlines
    small methods into them and the standalone `X::m` record stays at zero although the code runs.
    """
    if 'serpyco_rs' not in symbol:
        return None
    helper = _V0_HELPER.match(symbol)
    if (
        helper
        and helper.group(2) in _HELPERS
        and len(helper.group(2)) == int(helper.group(1))
        and len(helper.group(4)) == int(helper.group(3))
    ):
        return [helper.group(4)], _HELPERS[helper.group(2)]
    if symbol.startswith('_ZN'):
        if 'Encoder' in symbol:
            raise ValueError(f'legacy-mangled encoder symbol is not supported: {symbol}')
        return None
    m = _V0_MARKER.search(symbol)
    if not m:
        return None
    mlen = int(m.group(1))
    method = symbol[m.end() : m.end() + mlen]
    if method not in METHODS:
        return None
    prefix = symbol[: m.start()]
    if prefix.endswith('E') and _V0_CHECKED.search(prefix):
        inner = _last_ident(prefix[:-1])
        return (['Checked', inner] if inner else ['Checked']), method
    ty = _last_ident(prefix)
    if ty is None:
        raise ValueError(f'cannot find the self type in encoder symbol: {symbol}')
    return [ty], method


def function_counts(show_output: str) -> dict[str, int]:
    """`"<Type>::<method>"` -> executions summed over monomorphizations, from `show --all-functions --counts`."""
    counts: dict[str, int] = defaultdict(int)
    name = None
    seen_blocks = False
    for line in show_output.splitlines():
        if line.startswith('  ') and not line.startswith('    ') and line.endswith(':'):
            name = line.strip()[:-1].rsplit(';', 1)[-1]
        elif name is not None and line.strip().startswith('Block counts:'):
            seen_blocks = True
            key = classify(name)
            if key is not None:
                values = [int(x) for x in line.split('[', 1)[1].rstrip(' ]').split(',') if x.strip()]
                for ty in key[0]:
                    counts[f'{ty}::{key[1]}'] += max(values, default=0)
            name = None
    if not seen_blocks:
        raise ValueError('no "Block counts:" lines: run `llvm-profdata show --all-functions --counts`')
    return dict(counts)


def missing(methods: dict[str, set[str]], counts: dict[str, int], exempt: set[str]) -> list[str]:
    """Methods with a profile record whose summed count is zero; whole types without any record."""
    bad = []
    for ty, ms in sorted(methods.items()):
        if ty in exempt:
            continue
        recorded = [m for m in sorted(ms) if f'{ty}::{m}' in counts]
        if ms and not recorded:
            bad.append(f'{ty} (no profile record for any method: new or dead encoder)')
        bad += [f'{ty}::{m}' for m in recorded if counts[f'{ty}::{m}'] == 0]
    return bad


def pre_inlined(methods: dict[str, set[str]], counts: dict[str, int], exempt: set[str]) -> list[str]:
    return [
        f'{ty}::{m}'
        for ty, ms in sorted(methods.items())
        if ty not in exempt
        for m in sorted(ms)
        if f'{ty}::{m}' not in counts and any(f'{ty}::{x}' in counts for x in ms)
    ]


def _llvm_profdata() -> Path:
    sysroot = subprocess.run(['rustc', '--print', 'sysroot'], check=True, capture_output=True, text=True).stdout.strip()
    found = sorted(Path(sysroot, 'lib', 'rustlib').glob('*/bin/llvm-profdata*'))
    if not found:
        sys.exit('llvm-profdata not found: run `rustup component add llvm-tools`')
    return found[0]


def _train(tmp: Path) -> Path:
    raw = tmp / 'raw'
    env = {**os.environ, 'RUSTFLAGS': f'{os.environ.get("RUSTFLAGS", "")} -Cprofile-generate={raw}'.strip()}
    subprocess.run(['maturin', 'develop', '--release'], check=True, cwd=ROOT, env=env)
    subprocess.run([sys.executable, 'bench/pgo_train.py'], check=True, cwd=ROOT)
    merged = tmp / 'merged.profdata'
    subprocess.run([str(_llvm_profdata()), 'merge', '-o', str(merged), str(raw)], check=True)
    return merged


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--profdata', type=Path, help='merged profile to check instead of building one')
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory() as tmp:
        profdata = args.profdata or _train(Path(tmp))
        shown = subprocess.run(
            [str(_llvm_profdata()), 'show', '--all-functions', '--counts', str(profdata)],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    methods = encoder_methods(ENCODERS_RS.read_text())
    counts = function_counts(shown)
    covered = sum(1 for ty, ms in methods.items() for m in ms if counts.get(f'{ty}::{m}'))
    inlined = pre_inlined(methods, counts, EXEMPT)
    bad = missing(methods, counts, EXEMPT)
    print(f'covered: {covered}, pre-inlined (covered by caller): {len(inlined)}, missing: {len(bad)}')
    for name in inlined:
        print(f'  pre-inlined: {name}')
    for name in bad:
        print(f'  MISSING: {name}')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
