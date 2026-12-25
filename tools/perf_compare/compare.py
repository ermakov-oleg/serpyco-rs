"""Compare two serpyco-rs builds by callgrind instruction counts under `codspeed run` (simulation)."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import envkey
import tomllib
from callgrind_out import parse_profile_dirs
from report import Header, MatrixResult, MatrixRow, Side, compare, matrix_compare, parse_matrix, render, render_matrix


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


def matrix_selection(nodes: list[str]) -> str:
    """Results-cache selection for a matrix run: a different node list must not reuse another run's results."""
    return 'matrix:' + envkey.cache_key(*nodes)


def matrix_exit_code(res: MatrixResult) -> int:
    return 3 if res.missing or res.unstable else 0


def cache_paths(workdir: Path, run_id: str, side: str, wheel_id: str, results_key: str, *, no_cache: bool):
    """(wheel dir, results dir); run-unique per side with --no-cache, shared by identity otherwise."""
    if no_cache:
        root = workdir / 'runs' / run_id / 'work' / side
        return root / 'wheel', root / 'results'
    return workdir / 'wheels' / wheel_id, workdir / 'results' / results_key


def run(
    cmd: list[str],
    log: Path,
    env: dict[str, str] | None = None,
    cwd: Path | None = None,
    *,
    inherit: bool = True,
    stdout: Path | None = None,
) -> None:
    """The only subprocess entry point: output to `log` (stdout to `stdout` if given); non-zero raises StepError."""
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open('a') as f:
        f.write(f'$ {" ".join(cmd)}\n')
        f.flush()
        out = stdout.open('w') if stdout else f
        try:
            proc = subprocess.run(
                cmd,
                check=False,
                stdout=out,
                stderr=f if stdout else subprocess.STDOUT,
                cwd=cwd,
                env=envkey.child_env(env, inherit=inherit),
            )
        finally:
            if stdout:
                out.close()
    if proc.returncode != 0:
        raise StepError(log)


def capture(cmd: list[str], log: Path, **kw) -> str:
    """Run and return stdout only; stderr goes to the log."""
    out = log.with_suffix('.out')
    run(cmd, log, stdout=out, **kw)
    return out.read_text()


class Ctx:
    def __init__(self, args: argparse.Namespace, run_id: str):
        self.args = args
        self.workdir = Path(args.workdir).expanduser().resolve()
        self.repo = Path(args.repo).expanduser().resolve()
        self.run_id = run_id
        self.logs = self.workdir / 'logs' / run_id
        self.notes: list[str] = []
        self.codspeed = ''
        self.measure_venv = self.workdir / 'venv' / 'measure'

    def log(self, name: str) -> Path:
        return self.logs / f'{name}.log'

    def say(self, msg: str) -> None:
        sys.stderr.write(msg + '\n')
        with self.log('compare').open('a') as f:
            f.write(msg + '\n')

    def git(self, name: str, args: list[str]) -> str:
        return capture(['git', '-C', str(self.repo), *args], self.log(name))

    def measure_env(self) -> dict[str, str]:
        return envkey.measure_env(str(self.measure_venv), str(Path(self.codspeed).parent), str(Path.home()))


@dataclass
class SidePlan:
    side: str
    src: Source
    sha: str | None
    ident: str
    wheel_id: str
    key: str


def ensure_worktree(ctx: Ctx, name: str, sha: str, log: Path) -> Path:
    wt = ctx.workdir / 'wt' / name
    if (wt / '.git').exists():
        run(['git', '-C', str(wt), 'checkout', '-f', '--detach', sha], log)
    else:
        wt.parent.mkdir(parents=True, exist_ok=True)
        run(['git', '-C', str(ctx.repo), 'worktree', 'add', '--detach', '-f', str(wt), sha], log)
    return wt


Mode = Literal['pgo', 'fast']


def side_mode(a: argparse.Namespace, side: str, src: Source) -> Mode:
    """Published and CI wheels are PGO builds, so only a git side can be non-PGO."""
    if src.kind != 'git':
        return 'pgo'
    if a.fast:
        return 'fast'
    return getattr(a, f'{side}_build') or 'pgo'


def header_mode(base: Mode, head: Mode) -> Literal['PGO', 'non-PGO', 'mixed']:
    if base == head:
        return 'PGO' if base == 'pgo' else 'non-PGO'
    return 'mixed'


def uv_python(version: str) -> str:
    """A bare "3.14" may resolve to a free-threaded build; ask for the GIL one unless "t" is given."""
    return version if version.endswith('t') else f'{version}+gil'


def pgo_sync_groups(pyproject_text: str) -> list[str]:
    """Dependency groups a PGO build needs: `dev`, plus `pgo` while the commit still defines that group."""
    groups = tomllib.loads(pyproject_text).get('dependency-groups', {})
    return ['dev', 'pgo'] if 'pgo' in groups else ['dev']


def build_wheel(ctx: Ctx, side: str, sha: str, out: Path, mode: Mode) -> None:
    log = ctx.log(f'{side}-build')
    wt = ensure_worktree(ctx, f'build-{side}', sha, log)
    venv = wt / '.venv'
    groups = pgo_sync_groups((wt / 'pyproject.toml').read_text()) if mode == 'pgo' else ['dev']
    sync = ['uv', 'sync', '--locked', '--no-install-project', '--python', uv_python(ctx.args.python)]
    run(sync + [x for g in groups for x in ('--group', g)], log, cwd=wt)
    if ctx.args.no_cache:  # a stability check needs each build to start from a clean target dir
        target = ctx.workdir / 'runs' / ctx.run_id / 'work' / side / 'target'
    else:
        target = ctx.workdir / f'target-{mode}'
    env = {'VIRTUAL_ENV': str(venv), 'PATH': f'{venv}/bin:{os.environ["PATH"]}', 'CARGO_TARGET_DIR': str(target)}
    cmd = [str(venv / 'bin/maturin'), 'build', '--release', '-i', str(venv / 'bin/python'), '--out', str(out)]
    if mode == 'pgo':
        cmd.append('--pgo')
    run(cmd, log, env=env, cwd=wt)


def wheel_fingerprint(wheel_dir: Path) -> str:
    h = hashlib.sha256()
    for w in sorted(wheel_dir.glob('serpyco_rs-*.whl')):
        h.update(w.read_bytes())
    return h.hexdigest()


def atomic_dir(final: Path, fill) -> None:
    """Populate `<final>.tmp` via fill(tmp), then rename it into place."""
    tmp = final.with_name(final.name + '.tmp')
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    fill(tmp)
    shutil.rmtree(final, ignore_errors=True)
    tmp.replace(final)


def prepare_venv(ctx: Ctx, side: str, src: Source, wheel_dir: Path, bench_wt: Path) -> Path:
    """One venv path for both sides (sides run sequentially): synced exactly, then the side's serpyco-rs."""
    log = ctx.log(f'{side}-venv')
    venv = ctx.measure_venv
    python = uv_python(ctx.args.python)
    sync = ['uv', 'sync', '--locked', '--group', 'codspeed', '--no-install-project', '--python', python]
    run(sync, log, env={'UV_PROJECT_ENVIRONMENT': str(venv), 'VIRTUAL_ENV': ''}, cwd=bench_wt)
    install = ['uv', 'pip', 'install', '--python', str(venv / 'bin/python'), '--reinstall-package', 'serpyco-rs']
    if src.kind == 'pypi':
        install += ['--only-binary', 'serpyco-rs', f'serpyco-rs=={src.value}']
    else:
        wheels = wheel_dir if src.kind == 'git' else Path(src.value).expanduser()
        install += ['--no-index', '--no-deps', '--find-links', str(wheels), 'serpyco-rs']
    run(install, log)
    run([str(venv / 'bin/python'), '-m', 'compileall', '-q', '-j0', str(venv / 'lib'), 'bench'], log, cwd=bench_wt)
    return venv


def verify_install(ctx: Ctx, side: str, venv: Path, bench_wt: Path) -> dict:
    code = (
        'import serpyco_rs, importlib.metadata as m; '
        'print("PC_VERSION=" + m.version("serpyco-rs")); print("PC_FILE=" + serpyco_rs.__file__)'
    )
    log = ctx.log(f'{side}-verify')
    out = capture([str(venv / 'bin/python'), '-c', code], log, env=ctx.measure_env(), cwd=bench_wt, inherit=False)
    version, file = envkey.parse_marked(out, 'PC_VERSION'), envkey.parse_marked(out, 'PC_FILE')
    if not Path(file).resolve().is_relative_to(venv.resolve()):
        raise StepError(log)
    ctx.say(f'[{side}] serpyco_rs {version} from {file}')
    return {'version': version, 'file': file}


_COLLECTION_ERROR = re.compile(r'^ERROR (\S+\.py) - (.+)$', re.M)


def parse_collection_errors(out: str) -> list[tuple[str, str]]:
    """(module path, first error line) from pytest's short test summary."""
    return [(m[1], m[2].strip()) for m in _COLLECTION_ERROR.finditer(out)]


MAX_LISTED = 3
MAX_SAID = 20


def too_many_failures(failed: int, collected: int) -> bool:
    """A mostly-failed base means a broken build, not a missing feature."""
    return failed * 2 > collected


def base_gaps_note(collection_errors: list[tuple[str, str]], failed: int, failed_file: str, log: str) -> str | None:
    if not collection_errors and not failed:
        return None
    parts = []
    if collection_errors:
        shown = [f'{path}: {msg}' for path, msg in collection_errors[:MAX_LISTED]]
        if len(collection_errors) > MAX_LISTED:
            shown.append(f'...and {len(collection_errors) - MAX_LISTED} more')
        parts.append(f'{len(collection_errors)} collection errors ({"; ".join(shown)})')
    if failed:
        parts.append(f'{failed} run-time failures (ids in {failed_file})')
    return f'base gaps, absent from base results: {", ".join(parts)}; run log {log}'


def collect_ids(
    ctx: Ctx,
    side: str,
    venv: Path,
    bench_wt: Path,
    expr: str | None,
    *,
    tolerant: bool = False,
    matrix: list[str] | None = None,
) -> tuple[list[str], list[tuple[str, str]]]:
    """Node ids and collection errors; `tolerant` keeps going past modules that fail to import.

    With `matrix`, no -k/-m is applied and only the listed nodes that were collected are returned.
    """
    cmd = [str(venv / 'bin/python'), '-m', 'pytest', 'bench', '--ignore=bench/compare/test_benchmarks.py']
    cmd += ['--collect-only', '-q', '-p', 'no:cacheprovider']
    if tolerant:
        cmd.append('--continue-on-collection-errors')
    if matrix is None:
        cmd += ['-m', 'not final_holdout and not competitor']
        if expr:
            cmd += ['-k', expr]
    log = ctx.log(f'{side}-collect')
    try:
        out = capture(cmd, log, env=ctx.measure_env(), cwd=bench_wt, inherit=False)
    except StepError:
        if not tolerant:
            raise
        out = log.with_suffix('.out').read_text()  # nonzero exit is expected with collection errors
    ids = [line.strip() for line in out.splitlines() if '::' in line]
    if matrix is not None:
        wanted = set(matrix)
        ids = [i for i in ids if i in wanted]
    if not ids:
        raise StepError(log)
    errors = parse_collection_errors(out)
    for path, msg in errors:
        ctx.say(f'[{side}] collection error in {path}: {msg}')
    return ids, errors


def measure_script(py: str, *, tolerant: bool) -> str:
    # One pytest process per node id; the sentinel ($1) proves the loop finished, whatever codspeed's exit code says.
    # Tolerant mode records a failing id in $2 and goes on; strict mode stops at the first failure.
    on_fail = 'echo "$id" >> "$2"' if tolerant else 'exit 1'
    return (
        f'while IFS= read -r id; do {py} -m pytest "$id" --codspeed -q -p no:cacheprovider || {on_fail}; done < "$0" '
        '&& touch "$1"'
    )


def measure(
    ctx: Ctx, side: str, bench_wt: Path, *, ids: list[str], rep_dir: Path, rep: int, tolerant: bool = False
) -> list[str]:
    """Measures every id; returns the ids that failed (always empty unless `tolerant`)."""
    script = measure_script(f'{ctx.measure_venv}/bin/python', tolerant=tolerant)
    shards = [s for s in (ids[i :: ctx.args.jobs] for i in range(ctx.args.jobs)) if s]

    def one(j: int) -> None:
        prof = rep_dir / f'prof-{j}'
        prof.mkdir(parents=True)  # codspeed fails with "Cannot create log file" otherwise
        nodes, done, failed = rep_dir / f'nodes-{j}.txt', rep_dir / f'done-{j}', rep_dir / f'failed-{j}.txt'
        nodes.write_text('\n'.join(shards[j]) + '\n')
        cmd = [ctx.codspeed, 'run', '--mode', 'simulation', '--skip-upload', '--skip-setup']
        cmd += ['--profile-folder', str(prof), '--', 'bash', '-c', script, str(nodes), str(done), str(failed)]
        log = ctx.log(f'{side}-rep{rep}-shard{j}')
        run(cmd, log, env=ctx.measure_env(), cwd=bench_wt, inherit=False)
        if not done.exists():
            raise StepError(log)

    with ThreadPoolExecutor(len(shards)) as pool:
        for f in [pool.submit(one, j) for j in range(len(shards))]:
            f.result()
    return sorted({i for f in rep_dir.glob('failed-*.txt') for i in f.read_text().split('\n') if i})


def has_deterministic_training(ctx: Ctx, side: str, sha: str) -> bool:
    for name in ('pgo_fixed', 'pgo_workload'):
        try:
            ctx.git(f'{side}-pgo-check', ['cat-file', '-e', f'{sha}:bench/{name}.py'])
        except StepError:
            continue
        return True
    return False


def plan_side(
    ctx: Ctx, side: str, src: Source, sha: str | None, *, fingerprint: str, bench_content: str, expr, rustc: str
) -> SidePlan:
    a = ctx.args
    mode = side_mode(a, side, src)
    if src.kind == 'git':
        wheel_id = f'{sha}-{mode}-py{a.python}-rustc{rustc}'
        ident = wheel_id
        if mode == 'pgo' and not has_deterministic_training(ctx, side, sha):
            ctx.notes.append(f'{side} PGO training is time-based (non-deterministic)')
    elif src.kind == 'pypi':
        wheel_id = ident = f'pypi-{src.value}'
    else:
        wheel_id = ident = f'wheel-{wheel_fingerprint(Path(src.value).expanduser())}'
    key = envkey.results_key(ident, fingerprint, bench_content, expr or '', a.reps)
    return SidePlan(side, src, sha, ident, wheel_id, key)


def load_results(results: Path) -> list[dict]:
    return [parse_profile_dirs(sorted(r.glob('prof-*'))) for r in sorted(results.glob('rep*'))]


def run_side(
    ctx: Ctx, plan: SidePlan, bench_wt: Path, *, fingerprint: str, expr: str | None, matrix: list[str] | None = None
):
    """Returns (per-rep counts, serpyco_rs identity info, results dir)."""
    a, side = ctx.args, plan.side
    wheel_dir, results = cache_paths(ctx.workdir, ctx.run_id, side, plan.wheel_id, plan.key, no_cache=a.no_cache)

    if not a.no_cache and (results / 'meta.json').exists():
        ctx.say(f'[{side}] reusing cached results {results} (no rebuild, no re-measure)')
        return load_results(results), json.loads((results / 'meta.json').read_text()), results

    if plan.src.kind == 'git':
        if (wheel_dir / 'ok').exists() and not a.no_cache:
            ctx.say(f'[{side}] reusing cached wheel {wheel_dir}')
        else:
            ctx.say(f'[{side}] building wheel for {plan.ident}')
            wheel_dir.parent.mkdir(parents=True, exist_ok=True)
            atomic_dir(
                wheel_dir,
                lambda tmp: (build_wheel(ctx, side, plan.sha, tmp, side_mode(a, side, plan.src)), (tmp / 'ok').touch()),
            )
    ctx.say(f'[{side}] preparing venv')
    venv = prepare_venv(ctx, side, plan.src, wheel_dir, bench_wt)
    info = verify_install(ctx, side, venv, bench_wt)
    tolerant = side == 'base'
    ids, collection_errors = collect_ids(ctx, side, venv, bench_wt, expr, tolerant=tolerant, matrix=matrix)
    ctx.say(f'[{side}] measuring {len(ids)} benchmarks x {a.reps} reps')

    loaded: list[dict] = []

    def fill(tmp: Path) -> None:
        failed: set[str] = set()
        failed_file = results / 'failed.txt'  # tmp is renamed to `results` below
        for rep in range(a.reps):
            failed.update(measure(ctx, side, bench_wt, ids=ids, rep_dir=tmp / f'rep{rep}', rep=rep, tolerant=tolerant))
        (tmp / 'failed.txt').write_text(''.join(f'{i}\n' for i in sorted(failed)))
        for i in sorted(failed)[:MAX_SAID]:
            ctx.say(f'[{side}] failed: {i}')
        if len(failed) > MAX_SAID:
            ctx.say(f'[{side}] ...and {len(failed) - MAX_SAID} more failed')
        if too_many_failures(len(failed), len(ids)):  # raising here also keeps the cache entry uncommitted
            raise RuntimeError(
                f'{len(failed)} of {len(ids)} {side} benchmarks failed at run time (ids: {tmp}/failed.txt)'
            )
        loaded.extend(load_results(tmp))  # a parse failure must not leave a committed cache entry
        gaps = {
            'collection_errors': collection_errors,
            'failed': len(failed),
            'failed_file': str(failed_file),
            'log': str(ctx.logs),
        }
        info['gaps'] = gaps
        (tmp / 'meta.json').write_text(json.dumps({**info, 'fingerprint': fingerprint}))

    atomic_dir(results, fill)
    return loaded, info, results


def describe(plan: SidePlan, mode: Mode, info: dict) -> str:
    src = plan.src
    if src.kind == 'git':
        what = f'git:{plan.sha[:10]} {"non-PGO" if mode == "fast" else "PGO"}'
    elif src.kind == 'pypi':
        what = f'pypi:{src.value} (published wheel)'
    else:
        what = f'wheel:{src.value}'
    return f'{what} (serpyco_rs {info["version"]} from {info["file"]})'


def validate(a: argparse.Namespace) -> tuple[Source, Source]:
    base, head = parse_source(a.base), parse_source(a.head)
    if head.kind != 'git' and not a.bench_ref:
        raise ValueError('--head must be git:<rev> unless --bench-ref is given')
    if a.reps < 1 or a.jobs < 1:
        raise ValueError('--reps and --jobs must be >= 1')
    for side, src in (('base', base), ('head', head)):
        if getattr(a, f'{side}_build') and src.kind != 'git':
            raise ValueError(f'--{side}-build needs a git: {side}; published/CI wheels are fixed builds')
    return base, head


def host_fingerprint(ctx: Ctx) -> str:
    codspeed_version = capture([ctx.codspeed, '--version'], ctx.log('fingerprint-codspeed')).strip()
    py = capture(['uv', 'python', 'find', uv_python(ctx.args.python)], ctx.log('fingerprint-python-path')).strip()
    code = 'import sys; print("PC_PYV=" + sys.version.replace(chr(10), " "))'
    pyv = envkey.parse_marked(capture([py, '-c', code], ctx.log('fingerprint-python')), 'PC_PYV')
    return envkey.host_fingerprint(codspeed_version, pyv)


def rustc_id(ctx: Ctx) -> str:
    out = capture(['rustc', '-vV'], ctx.log('fingerprint-rustc'))
    return envkey.rustc_identity(out)


def head_reuses_base(plans: list[SidePlan], no_cache: bool) -> bool:
    """Head's results are served from base's cache entry (never with --no-cache: both sides are measured)."""
    return plans[0].key == plans[1].key and not no_cache


def pipeline(ctx: Ctx, base: Source, head: Source, matrix_rows: list[MatrixRow] | None) -> tuple[str, int]:
    """Returns (report text, exit code)."""
    a = ctx.args
    found = shutil.which('codspeed')
    if not found:
        raise RuntimeError('codspeed not found in PATH')
    ctx.codspeed = found
    revs = {'resolve-base': base, 'resolve-head': head}
    shas = {
        n: ctx.git(n, ['rev-parse', '--verify', f'{s.value}^{{commit}}']).strip() if s.kind == 'git' else None
        for n, s in revs.items()
    }
    bench_sha = ctx.git('resolve-bench', ['rev-parse', '--verify', f'{a.bench_ref or head.value}^{{commit}}']).strip()
    ctx.say(f'bench suite from {bench_sha[:10]}')
    bench_wt = ensure_worktree(ctx, 'bench', bench_sha, ctx.log('bench-worktree'))
    expr = selection_expr(a.all, a.k)
    nodes = None
    if matrix_rows is not None:
        nodes = [r.node for r in matrix_rows]
        expr = matrix_selection(nodes)  # results key only: collection gets `matrix=nodes` and applies no -k/-m
    fingerprint = host_fingerprint(ctx)
    rustc = rustc_id(ctx) if 'git' in (base.kind, head.kind) else ''
    bench_content = envkey.bench_content_id(lambda args: ctx.git('bench-content', args), bench_sha)
    plans = [
        plan_side(
            ctx,
            'base',
            base,
            shas['resolve-base'],
            fingerprint=fingerprint,
            bench_content=bench_content,
            expr=expr,
            rustc=rustc,
        ),
        plan_side(
            ctx,
            'head',
            head,
            shas['resolve-head'],
            fingerprint=fingerprint,
            bench_content=bench_content,
            expr=expr,
            rustc=rustc,
        ),
    ]
    if head_reuses_base(plans, a.no_cache):
        ctx.notes.append(
            'base and head resolve to the same build and results: head reuses base, so a zero delta is trivial'
        )
        ctx.say(f'warning: {ctx.notes[-1]}')
    results = [run_side(ctx, p, bench_wt, fingerprint=fingerprint, expr=expr, matrix=nodes) for p in plans]
    modes = [side_mode(a, p.side, p.src) for p in plans]
    for p, m, other in ((plans[0], modes[0], plans[1]), (plans[1], modes[1], plans[0])):
        if p.src.kind == 'git' and m == 'fast' and other.src.kind != 'git':
            ctx.notes.append(f'unequal pair: the {p.side} non-PGO build is compared with a published/CI wheel')
    header = Header(
        base=describe(plans[0], modes[0], results[0][1]),
        head=describe(plans[1], modes[1], results[1][1]),
        mode=header_mode(modes[0], modes[1]),
        python=a.python,
        selection=f'matrix:{Path(a.matrix).name}' if matrix_rows is not None else expr or 'all',
        notes=ctx.notes,
        results=None if a.no_cache else (str(results[0][2]), str(results[1][2])),
    )
    base_side, head_side = Side('base', results[0][0]), Side('head', results[1][0])
    cmp = compare(base_side, head_side) if matrix_rows is None else None
    mres = matrix_compare(base_side, head_side, matrix_rows) if matrix_rows is not None else None
    gaps = results[0][1].get('gaps')
    if gaps:
        errors = [tuple(e) for e in gaps['collection_errors']]
        note = base_gaps_note(errors, gaps['failed'], gaps['failed_file'], gaps['log'])
        if note:
            header.notes.append(note)
    if mres is not None:
        return render_matrix(mres, header), matrix_exit_code(mres)
    return render(cmp, header), 0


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


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--base', required=True, metavar='SRC', help='git:<rev> | pypi:<version> | wheel:<dir>')
    p.add_argument('--head', required=True, metavar='SRC', help='same formats as --base')
    p.add_argument('--bench-ref', help='commit whose bench/ is used for both sides (default: head commit)')
    p.add_argument('--run-id', help='run directory name (default: timestamp)')
    p.add_argument('--fast', action='store_true', help='plain --release build, no PGO (both git sides)')
    p.add_argument('--base-build', choices=('pgo', 'fast'), help='build mode of a git base (default: pgo)')
    p.add_argument('--head-build', choices=('pgo', 'fast'), help='build mode of a git head (default: pgo)')
    p.add_argument('--all', action='store_true', help='include competitor benchmarks')
    p.add_argument('-k', help='pytest -k expression selecting benchmarks')
    p.add_argument(
        '--matrix', metavar='FILE', help='fixed node list (one pytest node id per line, `nogeo` suffix); replaces -k'
    )
    p.add_argument('--reps', type=int, default=2, help='repetitions per side (default: 2)')
    p.add_argument('--jobs', type=int, default=os.cpu_count() or 1, help='parallel measurement shards (default: cpus)')
    p.add_argument('--python', default='3.14', help='Python version for builds and benchmarks (default: 3.14)')
    p.add_argument('--no-cache', action='store_true', help='build and measure both sides afresh, ignoring caches')
    p.add_argument('--workdir', default='~/perfcmp', help='working directory on this host')
    p.add_argument('--repo', default='~/serpyco-rs', help='git repo holding the commits to build')
    a = p.parse_args(argv)
    if a.matrix and (a.k or a.all):
        p.error('--matrix cannot be combined with -k or --all')
    if a.fast and (a.base_build or a.head_build):
        p.error('--fast cannot be combined with --base-build or --head-build')
    return a


def load_matrix(path: str) -> list[MatrixRow]:
    rows = parse_matrix(Path(path).expanduser().read_text())
    if not rows:
        raise ValueError(f'matrix {path} is empty')
    return rows


def main(argv: list[str]) -> int:
    a = parse_args(argv)
    ctx = Ctx(a, a.run_id or time.strftime('%Y%m%d-%H%M%S'))
    rundir = ctx.workdir / 'runs' / ctx.run_id
    rundir.mkdir(parents=True, exist_ok=True)
    ctx.logs.mkdir(parents=True, exist_ok=True)
    matrix_rows = None
    if a.matrix:  # read before taking the lock: a bad file fails fast without waiting for a running comparison
        try:
            matrix_rows = load_matrix(a.matrix)
        except (OSError, ValueError) as e:
            sys.stderr.write(f'error: bad --matrix {a.matrix}: {e}\n')
            return finish(rundir, 2)
    with (ctx.workdir / '.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            sys.stderr.write(f'error: another run holds {ctx.workdir / ".lock"}\n')
            return finish(rundir, 1)
        for stale in ('report.txt', 'exit_code'):
            (rundir / stale).unlink(missing_ok=True)
        try:
            base, head = validate(a)
            text, code = pipeline(ctx, base, head, matrix_rows)
        except StepError as e:
            sys.stderr.write(f'error: {e} (log: {e.log})\n')
            return finish(rundir, 1)
        except Exception as e:
            sys.stderr.write(f'error: {type(e).__name__}: {e} (log: {ctx.logs})\n')
            return finish(rundir, 1)
        finally:
            if a.no_cache:
                shutil.rmtree(rundir / 'work', ignore_errors=True)
    sys.stdout.write(text)
    return finish(rundir, code, text)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
