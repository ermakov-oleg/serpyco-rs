"""Pure helpers: measurement environment, host fingerprint and cache keys."""

import hashlib
import os
from collections.abc import Callable
from pathlib import Path


# Root-level inputs that affect how the bench suite imports and runs.
BENCH_INPUTS = ('bench', 'uv.lock', 'pyproject.toml', 'conftest.py', 'pytest.ini', 'setup.cfg', 'tox.ini')


def cache_key(*parts: str) -> str:
    return hashlib.sha256('\0'.join(parts).encode()).hexdigest()[:16]


def child_env(env: dict[str, str] | None, *, inherit: bool = True) -> dict[str, str]:
    """Environment for a subprocess; an empty value removes the variable."""
    merged = dict(os.environ) if inherit else {}
    merged.update(env or {})
    return {k: v for k, v in merged.items() if v != ''}


def measure_env(venv: str, codspeed_dir: str, home: str) -> dict[str, str]:
    """Fixed environment for measured processes: env size shifts the stack layout under valgrind."""
    return {
        'PATH': f'{venv}/bin:{codspeed_dir}:/usr/local/bin:/usr/bin:/bin',
        'HOME': home,
        'LANG': 'C.UTF-8',
        'PYTHONHASHSEED': '0',
    }


def parse_marked(text: str, marker: str) -> str:
    """Value of the last `<marker>=value` line, ignoring any other output."""
    for line in reversed(text.splitlines()):
        if line.startswith(marker + '='):
            return line[len(marker) + 1 :].strip()
    raise ValueError(f'marker {marker} not found in output')


def cpu_fingerprint(cpuinfo: str) -> str:
    fields = {}
    for line in cpuinfo.splitlines():
        name, _, value = line.partition(':')
        if name.strip() in ('model name', 'flags') and name.strip() not in fields:
            fields[name.strip()] = value.strip()
    flags = hashlib.sha256(fields.get('flags', '').encode()).hexdigest()[:8]
    return f'{fields.get("model name", "?")}/{flags}'


def host_fingerprint(codspeed_version: str, python_version: str) -> str:
    try:
        cpu = cpu_fingerprint(Path('/proc/cpuinfo').read_text())
    except OSError:
        cpu = 'unknown-cpu'
    glibc = os.confstr('CS_GNU_LIBC_VERSION') if hasattr(os, 'confstr') else 'unknown-libc'
    return f'{codspeed_version}|{glibc}|{cpu}|{python_version}'


def bench_content_id(git: Callable[[list[str]], str], sha: str) -> str:
    """Identity of the bench suite by content, so unrelated source edits keep the cache valid."""
    inputs = git(['ls-tree', sha, '--', *BENCH_INPUTS])
    names = git(['ls-tree', '--name-only', sha])  # the repo root is on sys.path
    return cache_key(inputs, names)


def results_key(ident: str, fingerprint: str, bench_content: str, selection: str, reps: int) -> str:
    return cache_key(ident, fingerprint, bench_content, selection, str(reps))


def rustc_identity(version_verbose: str) -> str:
    """Compiler release + commit from `rustc -vV`: a toolchain update must change the cache identity."""
    fields = dict(line.split(': ', 1) for line in version_verbose.splitlines() if ': ' in line)
    return f'{fields["release"]}-{fields["commit-hash"][:9]}'
