"""Compare two serpyco-rs builds by callgrind instruction counts under `codspeed run` (simulation)."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from callgrind_out import ProfileError, parse_profile_dirs
from report import Header, Side, compare, render


COMPETITORS = ('mashumaro', 'msgspec', 'orjson', 'ormsgpack', 'pydantic', 'marshmallow')


@dataclass(frozen=True)
class Source:
    kind: Literal['git', 'pypi', 'wheel']
    value: str


class StepError(Exception):
    def __init__(self, log: Path):
        super().__init__(f'{log.stem} failed')
        self.log = log


def parse_source(spec: str) -> Source:
    kind, sep, value = spec.partition(':')
    if not sep or not value or kind not in ('git', 'pypi', 'wheel'):
        raise ValueError(f'bad source {spec!r}: expected git:<rev> | pypi:<version> | wheel:<dir>')
    return Source(kind, value)  # type: ignore[arg-type]


def selection_expr(all_: bool, k: str | None) -> str | None:
    default = ' and '.join(f'not {c}' for c in COMPETITORS)
    if all_:
        return k
    return f'({k}) and {default}' if k else default


def cache_key(*parts: str) -> str:
    return hashlib.sha256('\0'.join(parts).encode()).hexdigest()[:16]


def cache_paths(workdir: Path, run_id: str, side: str, wheel_id: str, results_key: str, *, no_cache: bool):
    """(wheel dir, results dir); run-unique per side with --no-cache, shared by identity otherwise."""
    if no_cache:
        root = workdir / 'runs' / run_id / 'work' / side
        return root / 'wheel', root / 'results'
    return workdir / 'wheels' / wheel_id, workdir / 'results' / results_key


def _merged_env(env: dict[str, str] | None) -> dict[str, str]:
    merged = {**os.environ, **(env or {})}
    return {k: v for k, v in merged.items() if v != ''}  # '' unsets an inherited variable


def run(cmd: list[str], log: Path, env: dict[str, str] | None = None, cwd: Path | None = None) -> None:
    """The only subprocess entry point: output goes to `log`, a non-zero exit raises StepError."""
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open('a') as f:
        f.write(f'$ {" ".join(cmd)}\n')
        f.flush()
        proc = subprocess.run(
            cmd, check=False, stdout=f, stderr=subprocess.STDOUT, cwd=cwd, env={**os.environ, **(env or {})}
        )
    if proc.returncode != 0:
        raise StepError(log)


def capture(cmd: list[str], log: Path, **kw) -> str:
    log.unlink(missing_ok=True)
    run(cmd, log, **kw)
    return log.read_text().split('\n', 1)[1]  # drop the `$ cmd` line


class Ctx:
    def __init__(self, args: argparse.Namespace, run_id: str):
        self.args = args
        self.workdir = Path(args.workdir).expanduser().resolve()
        self.repo = Path(args.repo).expanduser().resolve()
        self.run_id = run_id
        self.logs = self.workdir / 'logs' / run_id
        self.mode = 'non-PGO' if args.fast else 'PGO'
        self.notes: list[str] = []

    def log(self, name: str) -> Path:
        return self.logs / f'{name}.log'

    def say(self, msg: str) -> None:
        sys.stderr.write(msg + '\n')
        with self.log('compare').open('a') as f:
            f.write(msg + '\n')


def resolve_rev(ctx: Ctx, rev: str) -> str:
    out = capture(['git', '-C', str(ctx.repo), 'rev-parse', '--verify', f'{rev}^{{commit}}'], ctx.log('resolve'))
    return out.strip()


def ensure_worktree(ctx: Ctx, name: str, sha: str, log: Path) -> Path:
    wt = ctx.workdir / 'wt' / name
    if (wt / '.git').exists():
        run(['git', '-C', str(wt), 'checkout', '-f', '--detach', sha], log)
    else:
        wt.parent.mkdir(parents=True, exist_ok=True)
        run(['git', '-C', str(ctx.repo), 'worktree', 'add', '--detach', '-f', str(wt), sha], log)
    return wt


def venv_env(venv: Path) -> dict[str, str]:
    return {'VIRTUAL_ENV': str(venv), 'PATH': f'{venv}/bin:{os.environ["PATH"]}'}


def build_wheel(ctx: Ctx, side: str, sha: str, out: Path) -> None:
    log = ctx.log(f'{side}-build')
    wt = ensure_worktree(ctx, f'build-{side}', sha, log)
    venv = wt / '.venv'
    group = 'dev' if ctx.args.fast else 'pgo'
    run(['uv', 'sync', '--locked', '--group', group, '--no-install-project', '--python', ctx.args.python], log, cwd=wt)
    env = {**venv_env(venv), 'CARGO_TARGET_DIR': str(ctx.workdir / f'target-{ctx.mode}')}
    cmd = [str(venv / 'bin/maturin'), 'build', '--release', '-i', str(venv / 'bin/python'), '--out', str(out)]
    if not ctx.args.fast:
        cmd.append('--pgo')
        pgo_fixed = subprocess.run(['git', '-C', str(wt), 'cat-file', '-e', f'{sha}:bench/pgo_fixed.py'], check=False)
        if pgo_fixed.returncode != 0:
            ctx.notes.append(f'{side} PGO training is time-based (non-deterministic)')
    run(cmd, log, env=env, cwd=wt)


def wheel_fingerprint(wheel_dir: Path) -> str:
    h = hashlib.sha256()
    for w in sorted(wheel_dir.glob('serpyco_rs-*.whl')):
        h.update(w.read_bytes())
    return h.hexdigest()


def atomic_dir(final: Path, fill) -> None:
    """Populate `<final>.tmp` via fill(tmp), then os.replace it into place."""
    tmp = final.with_name(final.name + '.tmp')
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    fill(tmp)
    shutil.rmtree(final, ignore_errors=True)
    tmp.replace(final)


def prepare_venv(ctx: Ctx, side: str, src: Source, wheel_dir: Path | None, bench_wt: Path) -> Path:
    log = ctx.log(f'{side}-venv')
    venv = ctx.workdir / 'venv' / side
    env = {'UV_PROJECT_ENVIRONMENT': str(venv)}
    env_run = {**env, 'VIRTUAL_ENV': ''}
    run(
        [
            'uv',
            'sync',
            '--locked',
            '--group',
            'codspeed',
            '--no-install-project',
            '--inexact',
            '--python',
            ctx.args.python,
        ],
        log,
        env=env_run,
        cwd=bench_wt,
    )
    install = ['uv', 'pip', 'install', '--python', str(venv / 'bin/python'), '--reinstall-package', 'serpyco-rs']
    if src.kind == 'pypi':
        install += ['--only-binary', 'serpyco-rs', f'serpyco-rs=={src.value}']
    else:
        wheels = wheel_dir if src.kind == 'git' else Path(src.value).expanduser()
        install += ['--no-index', '--no-deps', '--find-links', str(wheels), 'serpyco-rs']
    run(install, log)
    run([str(venv / 'bin/python'), '-m', 'compileall', '-q', '-j0', str(venv / 'lib'), 'bench'], log, cwd=bench_wt)
    return venv


def verify_install(ctx: Ctx, side: str, venv: Path, bench_wt: Path) -> dict[str, str]:
    code = 'import serpyco_rs, importlib.metadata as m; print(m.version("serpyco-rs")); print(serpyco_rs.__file__)'
    out = capture([str(venv / 'bin/python'), '-c', code], ctx.log(f'{side}-verify'), cwd=bench_wt).split('\n')
    version, file = out[0].strip(), out[1].strip()
    if not Path(file).resolve().is_relative_to(venv.resolve()):
        raise StepError(ctx.log(f'{side}-verify'))
    ctx.say(f'[{side}] serpyco_rs {version} from {file}')
    return {'version': version, 'file': file}


def collect_ids(ctx: Ctx, side: str, venv: Path, bench_wt: Path, expr: str | None) -> list[str]:
    cmd = [str(venv / 'bin/python'), '-m', 'pytest', 'bench', '--ignore=bench/compare/test_benchmarks.py']
    cmd += ['--collect-only', '-q', '-p', 'no:cacheprovider']
    if expr:
        cmd += ['-k', expr]
    out = capture(cmd, ctx.log(f'{side}-collect'), env={'PYTHONHASHSEED': '0'}, cwd=bench_wt)
    ids = [line.strip() for line in out.splitlines() if '::' in line]
    if not ids:
        raise StepError(ctx.log(f'{side}-collect'))
    return ids


def measure(ctx: Ctx, side: str, venv: Path, bench_wt: Path, *, ids: list[str], rep_dir: Path, rep: int) -> None:
    py = f'{venv}/bin/python'
    # one pytest process per node id so each benchmark is profiled in isolation
    script = f'while IFS= read -r id; do {py} -m pytest "$id" --codspeed -q -p no:cacheprovider || exit 1; done < "$0"'
    shards = [s for s in (ids[i :: ctx.args.jobs] for i in range(ctx.args.jobs)) if s]

    def one(j: int) -> None:
        prof = rep_dir / f'prof-{j}'
        prof.mkdir(parents=True)  # codspeed fails with "Cannot create log file" otherwise
        nodes = rep_dir / f'nodes-{j}.txt'
        nodes.write_text('\n'.join(shards[j]) + '\n')
        cmd = ['codspeed', 'run', '--mode', 'simulation', '--skip-upload', '--skip-setup']
        cmd += ['--profile-folder', str(prof), '--', 'bash', '-c', script, str(nodes)]
        run(cmd, ctx.log(f'{side}-rep{rep}-shard{j}'), env={'PYTHONHASHSEED': '0'}, cwd=bench_wt)

    with ThreadPoolExecutor(len(shards)) as pool:
        for f in [pool.submit(one, j) for j in range(len(shards))]:
            f.result()


def run_side(ctx: Ctx, side: str, src: Source, sha: str | None, bench_wt: Path, *, bench_sha: str, expr: str | None):
    """Returns (per-rep counts, serpyco_rs identity info)."""
    a = ctx.args
    if src.kind == 'git':
        wheel_id = f'{sha}-{"fast" if a.fast else "pgo"}'
        ident = wheel_id
    elif src.kind == 'pypi':
        wheel_id = ident = f'pypi-{src.value}'
    else:
        wheel_id = ident = f'wheel-{wheel_fingerprint(Path(src.value).expanduser())}'
    key = cache_key(ident, a.python, bench_sha, expr or '', str(a.reps))
    wheel_dir, results = cache_paths(ctx.workdir, ctx.run_id, side, wheel_id, key, no_cache=a.no_cache)

    if not a.no_cache and (results / 'meta.json').exists():
        ctx.say(f'[{side}] reusing cached results {results} (no rebuild, no re-measure)')
        info = json.loads((results / 'meta.json').read_text())
        return [parse_profile_dirs(sorted(r.glob('prof-*'))) for r in sorted(results.glob('rep*'))], info

    if src.kind == 'git':
        if (wheel_dir / 'ok').exists() and not a.no_cache:
            ctx.say(f'[{side}] reusing cached wheel {wheel_dir}')
        else:
            ctx.say(f'[{side}] building wheel for {ident}')
            wheel_dir.parent.mkdir(parents=True, exist_ok=True)
            atomic_dir(wheel_dir, lambda tmp: (build_wheel(ctx, side, sha, tmp), (tmp / 'ok').touch()))
    ctx.say(f'[{side}] preparing venv')
    venv = prepare_venv(ctx, side, src, wheel_dir, bench_wt)
    info = verify_install(ctx, side, venv, bench_wt)
    ids = collect_ids(ctx, side, venv, bench_wt, expr)
    ctx.say(f'[{side}] measuring {len(ids)} benchmarks x {a.reps} reps')

    def fill(tmp: Path) -> None:
        for rep in range(a.reps):
            measure(ctx, side, venv, bench_wt, ids=ids, rep_dir=tmp / f'rep{rep}', rep=rep)
        (tmp / 'meta.json').write_text(json.dumps(info))

    atomic_dir(results, fill)
    return [parse_profile_dirs(sorted(r.glob('prof-*'))) for r in sorted(results.glob('rep*'))], info


def describe(src: Source, sha: str | None, ctx: Ctx, info: dict[str, str]) -> str:
    what = f'git:{sha[:10]}' if sha else f'{src.kind}:{src.value}'
    return f'{what} (serpyco_rs {info["version"]} from {info["file"]})'


def validate(a: argparse.Namespace) -> tuple[Source, Source]:
    base, head = parse_source(a.base), parse_source(a.head)
    if head.kind != 'git' and not a.bench_ref:
        raise ValueError('--head must be git:<rev> unless --bench-ref is given')
    if a.reps < 1 or a.jobs < 1:
        raise ValueError('--reps and --jobs must be >= 1')
    return base, head


def pipeline(ctx: Ctx, base: Source, head: Source) -> str:
    a = ctx.args
    shas = {}
    for side, src in (('base', base), ('head', head)):
        shas[side] = resolve_rev(ctx, src.value) if src.kind == 'git' else None
    bench_sha = resolve_rev(ctx, a.bench_ref or head.value)
    ctx.say(f'bench suite from {bench_sha[:10]}')
    bench_wt = ensure_worktree(ctx, 'bench', bench_sha, ctx.log('bench-worktree'))
    expr = selection_expr(a.all, a.k)
    results = {}
    for side, src in (('base', base), ('head', head)):
        results[side] = run_side(ctx, side, src, shas[side], bench_wt, bench_sha=bench_sha, expr=expr)
    header = Header(
        base=describe(base, shas['base'], ctx, results['base'][1]),
        head=describe(head, shas['head'], ctx, results['head'][1]),
        mode=ctx.mode,  # type: ignore[arg-type]
        python=a.python,
        selection=expr or 'all',
        notes=ctx.notes,
    )
    cmp = compare(Side('base', results['base'][0]), Side('head', results['head'][0]))
    return render(cmp, header)


def finish(rundir: Path, code: int, text: str | None = None) -> int:
    if text is not None:
        (rundir / 'report.txt').write_text(text)
    (rundir / 'exit_code').write_text(f'{code}\n')
    link = rundir.parent.parent / 'last'
    tmp = link.with_name('last.tmp')
    tmp.unlink(missing_ok=True)
    tmp.symlink_to(rundir)
    tmp.replace(link)
    return code


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--base', required=True)
    p.add_argument('--head', required=True)
    p.add_argument('--bench-ref')
    p.add_argument('--run-id')
    p.add_argument('--fast', action='store_true', help='plain --release build, no PGO')
    p.add_argument('--all', action='store_true', help='include competitor benchmarks')
    p.add_argument('-k')
    p.add_argument('--reps', type=int, default=2)
    p.add_argument('--jobs', type=int, default=os.cpu_count() or 1)
    p.add_argument('--python', default='3.13')
    p.add_argument('--no-cache', action='store_true')
    p.add_argument('--workdir', default='~/perfcmp')
    p.add_argument('--repo', default='~/serpyco-rs')
    a = p.parse_args(argv)
    try:
        base, head = validate(a)
    except ValueError as e:
        sys.stderr.write(f'error: {e}\n')
        return 1
    run_id = a.run_id or time.strftime('%Y%m%d-%H%M%S')
    ctx = Ctx(a, run_id)
    rundir = ctx.workdir / 'runs' / run_id
    rundir.mkdir(parents=True, exist_ok=True)
    ctx.logs.mkdir(parents=True, exist_ok=True)
    try:
        text = pipeline(ctx, base, head)
    except StepError as e:
        sys.stderr.write(f'error: {e} (log: {e.log})\n')
        return finish(rundir, 1)
    except ProfileError as e:
        sys.stderr.write(f'error: profile parsing failed: {e} (logs: {ctx.logs})\n')
        return finish(rundir, 1)
    finally:
        if a.no_cache:
            shutil.rmtree(rundir / 'work', ignore_errors=True)
    sys.stdout.write(text)
    return finish(rundir, 0, text)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
