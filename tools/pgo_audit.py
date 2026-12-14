"""Check that PGO training gives every encoder method its own profile counts (issue #313).

Reads `llvm-profdata show --all-functions --counts` (rustc v0 symbols, max of a record's block counts).
Per `Type::method` of src/serializer/encoders.rs, in four buckets:
- direct: the standalone record (the vtable body, run by root serializers and dyn leaves) has counts;
- credited-only: standalone record is zero, only the copies inlined into `Checked<X>` or the `array_*_items::<X>`
  helpers ran. Those are separate machine code, so it fails unless listed in ALLOWED with a reason;
- missing: a record with zero counts everywhere;
- no record: no standalone record at all. Empirically every method has one, so this means classifier drift.
Separately, every monomorphization of the generic array/dict helpers over Int/Float/String/Boolean must have run:
plain scalar items dispatch through them, so a zero there is a hole the buckets above do not see.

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
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
ENCODERS_RS = ROOT / 'src' / 'serializer' / 'encoders.rs'
METHODS = ('load', 'dump', 'load_format', 'dump_format')
# Never constructed by serializers built from real types, but trained by an explicit loop.
EXEMPT: set[str] = set()
# `Type::method` -> why a credited-only method is acceptable.
ALLOWED: dict[str, str] = {}

_IMPL = re.compile(r'^impl(?:<[^{]*?>)?\s+Encoder\s+for\s+(\w+)[^{]*\{', re.MULTILINE)
_RAW_OPEN = re.compile(r'r(#*)"')
_CHAR = re.compile(r"'(?:\\(?:u\{[0-9a-fA-F_]+\}|x[0-9a-fA-F]{2}|.)|[^\\'])'")
_FN = re.compile(r'\bfn\s+(load_format|dump_format|load|dump)\b')


def mask_literals(src: str) -> str:
    """Blank out comments and string/char literals (same length), so braces inside them are not counted."""
    out = list(src)
    i, n = 0, len(src)

    def blank(a: int, b: int) -> None:
        for k in range(a, b):
            if out[k] != '\n':
                out[k] = ' '

    while i < n:
        c = src[i]
        if src.startswith('//', i):
            j = src.find('\n', i)
            j = n if j < 0 else j
            blank(i, j)
            i = j
        elif src.startswith('/*', i):
            depth, j = 1, i + 2
            while j < n and depth:
                if src.startswith('/*', j):
                    depth, j = depth + 1, j + 2
                elif src.startswith('*/', j):
                    depth, j = depth - 1, j + 2
                else:
                    j += 1
            blank(i, j)
            i = j
        elif (
            c == 'r'
            and (i == 0 or not (src[i - 1].isalnum() or src[i - 1] == '_') or src[i - 1] == 'b')
            and (m := _RAW_OPEN.match(src, i))
        ):
            end = src.find('"' + '#' * len(m.group(1)), m.end())
            j = n if end < 0 else end + 1 + len(m.group(1))
            blank(i, j)
            i = j
        elif c == '"':
            j = i + 1
            while j < n and src[j] != '"':
                j += 2 if src[j] == '\\' else 1
            blank(i, j + 1)
            i = j + 1
        elif c == "'":
            # `'x'` and `'\n'` are chars; anything else (`'a`, `'static`) is a lifetime.
            m = _CHAR.match(src, i)
            if m:
                blank(i, m.end())
                i = m.end()
            else:
                i += 1
        else:
            i += 1
    return ''.join(out)


def encoder_methods(src: str) -> dict[str, set[str]]:
    src = mask_literals(src)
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
SCALAR_ENCODERS = ('IntEncoder', 'FloatEncoder', 'StringEncoder', 'BooleanEncoder')
_V0_HELPER = re.compile(r'^_RINv\w*?8encoders(\d+)([a-z_]+)NtB[0-9A-Za-z]*_(\d+)([A-Za-z]+)E')


def _last_ident(prefix: str) -> str | None:
    found = None
    for m in _DIGITS.finditer(prefix):
        n = int(m.group())
        if n and m.end() + n == len(prefix):
            found = prefix[m.end() :]
    return found


def _helper_instance(symbol: str) -> tuple[str, str] | None:
    """`(helper, Type)` for a `helper::<Type>` monomorphization symbol of the generic array/dict helpers."""
    m = _V0_HELPER.match(symbol)
    if m and m.group(2) in _HELPERS and len(m.group(2)) == int(m.group(1)) and len(m.group(4)) == int(m.group(3)):
        return m.group(2), m.group(4)
    return None


def classify(symbol: str) -> tuple[str | None, list[str], str] | None:
    """`(direct Type, credited Types, method)` for a serpyco `Encoder` trait method symbol, else None.

    Helpers and `Checked<X>` credit X; only the standalone `X::m` symbol is direct.
    """
    if 'serpyco_rs' not in symbol:
        return None
    helper = _helper_instance(symbol)
    if helper:
        return None, [helper[1]], _HELPERS[helper[0]]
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
        return 'Checked', [inner] if inner else [], method
    ty = _last_ident(prefix)
    if ty is None:
        raise ValueError(f'cannot find the self type in encoder symbol: {symbol}')
    return ty, [], method


@dataclass
class Count:
    has_record: bool = False
    direct: int = 0
    credited: int = 0


def _block_counts(show_output: str) -> Iterator[tuple[str, list[int]]]:
    """`(symbol, block counts)` per function record of `show --all-functions --counts`."""
    name = None
    for line in show_output.splitlines():
        if line.startswith('  ') and not line.startswith('    ') and line.endswith(':'):
            name = line.strip()[:-1].rsplit(';', 1)[-1]
        elif name is not None and line.strip().startswith('Block counts:'):
            yield name, [int(x) for x in line.split('[', 1)[1].rstrip(' ]').split(',') if x.strip()]
            name = None


def function_counts(show_output: str) -> dict[str, Count]:
    """`"<Type>::<method>"` -> counts summed over monomorphizations, from `show --all-functions --counts`."""
    counts: dict[str, Count] = defaultdict(Count)
    seen_blocks = False
    for name, values in _block_counts(show_output):
        seen_blocks = True
        key = classify(name)
        if key is not None:
            direct, credited, method = key
            top = max(values, default=0)
            if direct:
                c = counts[f'{direct}::{method}']
                c.has_record = True
                c.direct += top
            for ty in credited:
                counts[f'{ty}::{method}'].credited += top
    if not seen_blocks:
        raise ValueError('no "Block counts:" lines: run `llvm-profdata show --all-functions --counts`')
    return dict(counts)


def helper_counts(show_output: str) -> dict[str, int]:
    """`"<helper><<Type>>"` -> max block count over the records of one helper monomorphization.

    The max, not the first counter: with spanning-tree counter pruning the first counter of a hot function can be 0.
    """
    result: dict[str, int] = {}
    for name, values in _block_counts(show_output):
        helper = _helper_instance(name) if 'serpyco_rs' in name else None
        if helper:
            key = f'{helper[0]}<{helper[1]}>'
            result[key] = max(result.get(key, 0), max(values, default=0))
    return result


def cold_helpers(helpers: dict[str, int]) -> list[str]:
    """Failures for scalar helper instantiations that never ran, or that have no record at all."""
    failures = []
    for helper in _HELPERS:
        for ty in SCALAR_ENCODERS:
            key = f'{helper}<{ty}>'
            if key not in helpers:
                failures.append(f'{key} (no profile record: helper inlined away or renamed)')
            elif not helpers[key]:
                failures.append(f'{key} (zero counts: the training never runs this instantiation)')
    return failures


@dataclass
class Audit:
    direct: list[str]
    credited_only: list[str]
    missing: list[str]
    no_record: list[str]

    def failures(self, allowed: dict[str, str]) -> list[str]:
        return [
            *(f'{n} (zero counts everywhere)' for n in self.missing),
            *(f'{n} (no standalone profile record: classifier drift or dead method)' for n in self.no_record),
            *(f'{n} (credited-only: standalone body never ran)' for n in self.credited_only if n not in allowed),
        ]


def audit(methods: dict[str, set[str]], counts: dict[str, Count], exempt: set[str]) -> Audit:
    result = Audit([], [], [], [])
    for ty, ms in sorted(methods.items()):
        if ty in exempt:
            continue
        for m in sorted(ms):
            name = f'{ty}::{m}'
            c = counts.get(name, Count())
            if not c.has_record:
                result.no_record.append(name)
            elif c.direct:
                result.direct.append(name)
            elif c.credited:
                result.credited_only.append(name)
            else:
                result.missing.append(name)
    return result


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
    result = audit(encoder_methods(ENCODERS_RS.read_text(encoding='utf-8')), function_counts(shown), EXEMPT)
    bad = [*result.failures(ALLOWED), *cold_helpers(helper_counts(shown))]
    print(
        f'direct: {len(result.direct)}, credited-only: {len(result.credited_only)}, '
        f'missing: {len(result.missing)}, no record: {len(result.no_record)}'
    )
    for name in result.credited_only:
        print(f'  credited-only: {name}' + (f' (allowed: {ALLOWED[name]})' if name in ALLOWED else ''))
    for line in bad:
        print(f'  FAIL: {line}')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
