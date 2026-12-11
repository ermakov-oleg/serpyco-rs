"""Compare two sets of callgrind counts and render a text report."""

import math
import re
from dataclasses import dataclass
from typing import Literal

from callgrind_out import Counts


@dataclass
class Side:
    label: str
    counts: list[dict[str, Counts]]


@dataclass
class Header:
    base: str
    head: str
    mode: Literal['PGO', 'non-PGO', 'mixed']
    python: str
    selection: str
    notes: list[str]
    results: tuple[str, str] | None = None  # base, head profile dirs on the host


# Ir spreads and base-vs-head deltas within max(NOISE_ABS_IR, NOISE_REL * min Ir) are noise.
NOISE_ABS_IR = 1000
NOISE_REL = 0.001


def _pct(base: int, head: int) -> float:
    return (head - base) / base * 100


def _within_noise(a: int, b: int) -> bool:
    return abs(b - a) <= max(NOISE_ABS_IR, NOISE_REL * min(a, b))


@dataclass
class Row:
    name: str
    base: Counts
    head: Counts

    @property
    def delta_ir_pct(self) -> float:
        return _pct(self.base.ir, self.head.ir)

    @property
    def delta_ct_pct(self) -> float:
        return _pct(self.base.ct, self.head.ct)


@dataclass
class Comparison:
    rows: list[Row]
    unstable: list[str]
    added: list[str]
    removed: list[str]


def _inconsistent(side: Side, name: str) -> bool:
    """Missing from some repetition, or Ir spread between repetitions exceeds the noise tolerance."""
    if any(name not in rep for rep in side.counts):
        return True
    irs = [rep[name].ir for rep in side.counts]
    return not _within_noise(min(irs), max(irs))


def compare(base: Side, head: Side) -> Comparison:
    if not base.counts or not head.counts:
        raise ValueError('each side needs at least one repetition')
    b_names = set().union(*base.counts)
    h_names = set().union(*head.counts)
    common = b_names & h_names
    unstable = sorted(n for n in common if _inconsistent(base, n) or _inconsistent(head, n))
    b, h = base.counts[0], head.counts[0]
    rows = [Row(n, b[n], h[n]) for n in sorted(common - set(unstable))]
    rows.sort(key=lambda r: abs(r.delta_ct_pct), reverse=True)
    return Comparison(rows, unstable, sorted(h_names - b_names), sorted(b_names - h_names))


def render(cmp: Comparison, header: Header) -> str:
    lines = _header_lines(header)
    lines.append('')
    if not cmp.rows:
        lines.append('no comparable stable benchmarks')
    else:
        visible = [r for r in cmp.rows if not _within_noise(r.base.ir, r.head.ir)]
        if not visible:
            lines.append(f'no changes beyond noise ({len(cmp.rows)} benchmarks compared)')
        else:
            width = max(len(r.name) for r in visible)
            lines.append(
                f'{"benchmark":<{width}}  {"Ct base":>14} {"Ct head":>14} {"dCt":>8}'
                f'  {"Ir base":>12} {"Ir head":>12} {"dIr":>8}'
            )
            for r in visible:
                lines.append(
                    f'{r.name:<{width}}  {r.base.ct:>14,} {r.head.ct:>14,} {r.delta_ct_pct:>+7.2f}%'
                    f'  {r.base.ir:>12,} {r.head.ir:>12,} {r.delta_ir_pct:>+7.2f}%'
                )
            hidden = len(cmp.rows) - len(visible)
            if hidden:
                lines.append(
                    f'{hidden} benchmarks within noise (|dIr| <= max({NOISE_ABS_IR}, {NOISE_REL:.1%})) not shown'
                )
    for title, names in (
        (
            f'Unstable (Ir spread between repetitions > max({NOISE_ABS_IR}, {NOISE_REL:.1%}), excluded from ranking)',
            cmp.unstable,
        ),
        ('Added (head only)', cmp.added),
        ('Removed (base only)', cmp.removed),
    ):
        if names:
            lines += ['', f'{title}:'] + [f'  {n}' for n in names]
    return '\n'.join(lines) + '\n'


@dataclass(frozen=True)
class MatrixRow:
    node: str
    geomean: bool


@dataclass
class MatrixLine:
    node: str
    base_ir: list[int]
    head_ir: list[int]
    delta_ir_pct: float
    geomean: bool


@dataclass
class MatrixResult:
    rows: list[MatrixLine]
    missing: list[str]
    unstable: list[str]
    geomean_ir_pct: float | None
    worst: MatrixLine | None
    geomean_rows: int = 0


_COMMENT = re.compile(r'(^|\s)#')  # a `#` inside a node id (no preceding whitespace) is not a comment


def parse_matrix(text: str) -> list[MatrixRow]:
    rows: list[MatrixRow] = []
    seen: set[str] = set()
    for raw in text.splitlines():
        line = _COMMENT.split(raw, maxsplit=1)[0].strip()
        if not line:
            continue
        node, _, flag = line.rpartition(' ')
        row = MatrixRow(node.strip(), False) if node and flag == 'nogeo' else MatrixRow(line, True)
        if row.node in seen:
            raise ValueError(f'matrix lists {row.node} more than once')
        seen.add(row.node)
        rows.append(row)
    return rows


def matrix_compare(base: Side, head: Side, matrix: list[MatrixRow]) -> MatrixResult:
    if not base.counts or not head.counts:
        raise ValueError('each side needs at least one repetition')
    rows: list[MatrixLine] = []
    missing: list[str] = []
    unstable: list[str] = []
    stable: list[MatrixLine] = []
    for m in matrix:
        if any(m.node not in rep for rep in (*base.counts, *head.counts)):
            missing.append(m.node)
            continue
        b = [rep[m.node].ir for rep in base.counts]
        h = [rep[m.node].ir for rep in head.counts]
        line = MatrixLine(m.node, b, h, _pct(sum(b) / len(b), sum(h) / len(h)), m.geomean)
        rows.append(line)
        if _inconsistent(base, m.node) or _inconsistent(head, m.node):
            unstable.append(m.node)  # noisy rows stay visible but do not feed the geomean
        elif m.geomean:
            stable.append(line)
    geomean = None
    if stable:
        geomean = (math.exp(sum(math.log1p(r.delta_ir_pct / 100) for r in stable) / len(stable)) - 1) * 100
    worst = max(stable, key=lambda r: r.delta_ir_pct, default=None)
    return MatrixResult(rows, missing, unstable, geomean, worst, len(stable))


def _header_lines(header: Header) -> list[str]:
    lines = [
        f'base: {header.base}',
        f'head: {header.head}',
        f'python: {header.python}   selection: {header.selection}',
    ]
    if header.results:
        lines.append(f'results: base {header.results[0]}  head {header.results[1]}')
    if header.mode == 'non-PGO':
        lines.append('mode: non-PGO (wheels built without profile-guided optimization)')
    if header.mode == 'mixed':
        lines.append('mode: mixed (one side built with PGO, the other without)')
    lines += [f'note: {n}' for n in header.notes]
    return lines


def render_matrix(res: MatrixResult, header: Header) -> str:
    lines = _header_lines(header) + ['']
    unstable = set(res.unstable)
    if res.rows:
        width = max(len(r.node) for r in res.rows)
        for r in res.rows:
            base = ' '.join(f'{v:,}' for v in r.base_ir)
            head = ' '.join(f'{v:,}' for v in r.head_ir)
            flag = ('' if r.geomean else '  (nogeo)') + ('  (unstable)' if r.node in unstable else '')
            lines.append(f'{r.node:<{width}}  Ir base [{base}]  Ir head [{head}]  dIr {r.delta_ir_pct:+.2f}%{flag}')
        lines.append('')
    if res.geomean_ir_pct is None:
        lines.append('geomean dIr: n/a')
    else:
        lines.append(f'geomean dIr: {res.geomean_ir_pct:+.2f}% over {res.geomean_rows} of {len(res.rows)} rows')
    if res.worst:
        lines.append(f'worst (geomean rows): {res.worst.node} {res.worst.delta_ir_pct:+.2f}%')
    for title, names in (('MISSING (absent from some repetition)', res.missing), ('UNSTABLE', res.unstable)):
        if names:
            lines += ['', f'{title}:'] + [f'  {n}' for n in names]
    return '\n'.join(lines) + '\n'
