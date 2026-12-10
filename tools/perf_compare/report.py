"""Compare two sets of callgrind counts and render a text report."""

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
    mode: Literal['PGO', 'non-PGO']
    python: str
    selection: str
    notes: list[str]


def _pct(base: int, head: int) -> float:
    return (head - base) / base * 100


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


def _varies(side: Side, name: str) -> bool:
    irs = {rep[name].ir for rep in side.counts if name in rep}
    return len(irs) > 1


def compare(base: Side, head: Side) -> Comparison:
    b, h = base.counts[0], head.counts[0]
    common = b.keys() & h.keys()
    unstable = sorted(n for n in common if _varies(base, n) or _varies(head, n))
    rows = [Row(n, b[n], h[n]) for n in sorted(common - set(unstable))]
    rows.sort(key=lambda r: abs(r.delta_ct_pct), reverse=True)
    return Comparison(rows, unstable, sorted(h.keys() - b.keys()), sorted(b.keys() - h.keys()))


def render(cmp: Comparison, header: Header) -> str:
    lines = [
        f'base: {header.base}',
        f'head: {header.head}',
        f'python: {header.python}   selection: {header.selection}',
    ]
    if header.mode == 'non-PGO':
        lines.append('mode: non-PGO (wheels built without profile-guided optimization)')
    lines += [f'note: {n}' for n in header.notes]
    lines.append('')
    if cmp.rows:
        width = max(len(r.name) for r in cmp.rows)
        lines.append(
            f'{"benchmark":<{width}}  {"Ct base":>14} {"Ct head":>14} {"dCt":>8}'
            f'  {"Ir base":>12} {"Ir head":>12} {"dIr":>8}'
        )
        for r in cmp.rows:
            lines.append(
                f'{r.name:<{width}}  {r.base.ct:>14,} {r.head.ct:>14,} {r.delta_ct_pct:>+7.2f}%'
                f'  {r.base.ir:>12,} {r.head.ir:>12,} {r.delta_ir_pct:>+7.2f}%'
            )
    else:
        lines.append('no comparable stable benchmarks')
    for title, names in (
        ('Unstable (Ir differs between repetitions, excluded from ranking)', cmp.unstable),
        ('Added (head only)', cmp.added),
        ('Removed (base only)', cmp.removed),
    ):
        if names:
            lines += ['', f'{title}:'] + [f'  {n}' for n in names]
    return '\n'.join(lines) + '\n'
