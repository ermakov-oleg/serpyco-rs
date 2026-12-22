"""Draws the README benchmark charts as SVG from the results `graph.aggregate()` reads (#273)."""

import math
from html import escape
from pathlib import Path
from statistics import median

from graph import order, tables


# File name, chart title, load group, dump group (as `graph.tables` titles them); shown two in a row.
CASES = (
    ('objects-dict', '1,000 small objects, dict', 'load with validate', 'dump'),
    ('issue-dict', 'GitHub issue, dict', 'load github issue', 'dump github issue'),
    ('objects-json', '1,000 small objects, JSON bytes', 'load from bytes', 'dump to bytes'),
    (
        'objects-msgpack',
        '1,000 small objects, MessagePack bytes',
        'load from bytes (MessagePack)',
        'dump to bytes (MessagePack)',
    ),
    ('issue-json', 'GitHub issue, JSON bytes', 'load github issue from bytes', 'dump github issue to bytes'),
    (
        'issue-msgpack',
        'GitHub issue, MessagePack bytes',
        'load github issue from bytes (MessagePack)',
        'dump github issue to bytes (MessagePack)',
    ),
)
NAMES = {
    'serpyco_rs': 'serpyco-rs',
    'serpyco_rs_codec': 'serpyco-rs',
    'serpyco_rs_codec_msgpack': 'serpyco-rs',
    'serpyco_rs+orjson': 'serpyco-rs + orjson',
    'serpyco_rs+ormsgpack': 'serpyco-rs + ormsgpack',
    'msgspec': 'msgspec (Struct)',
    'msgspec_msgpack': 'msgspec (Struct)',
    'msgspec_struct': 'msgspec (Struct)',
    'msgspec_dataclass': 'msgspec (dataclass)',
    'mashumaro+orjson': 'mashumaro + orjson',
    'mashumaro+ormsgpack': 'mashumaro + ormsgpack',
}
# An image cannot see GitHub's theme, only the system's, so each chart paints its own background.
STYLE = """
text{font:13px -apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans",Helvetica,Arial,sans-serif;fill:#191919}
.bg{fill:#fff}.title{font-size:15px;font-weight:600}.note{font-size:12px;fill:#666}.own{font-weight:600}
.bar{fill:#b4b8be}.bar.own,.dot{fill:#257de0}.dot{fill-opacity:.6}.grid{stroke:#e4e4e4}.base{stroke:#666;stroke-width:1.5}
@media(prefers-color-scheme:dark){text{fill:#efefef}.bg{fill:#191919}.note{fill:#9c9c9c}.bar{fill:#62666c}
.bar.own,.dot{fill:#338ced}.grid{stroke:#333}.base{stroke:#9c9c9c}}
"""
END = {'end': ' text-anchor="end"', 'middle': ' text-anchor="middle"', '': ''}


def _text(x, y, value, cls='', anchor=''):
    return f'<text x="{x:.1f}" y="{y:.1f}" class="{cls}"{END[anchor]}>{escape(value)}</text>'


def _svg(width, height, title, body):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        f'role="img"><title>{escape(title)}</title><style>{STYLE}</style>'
        f'<rect class="bg" width="{width}" height="{height}" rx="8"/>\n' + '\n'.join(body) + '\n</svg>\n'
    )


def _latency(us):
    if us >= 1000:
        return f'{us / 1000:.1f} ms'
    return f'{us:.0f} µs' if us >= 100 else f'{us:.1f} µs'


def case_chart(title, panels):
    """Bars of the median latency, fastest first, one panel per operation."""
    width, left, right = 400, 180, 326
    body = [_text(16, 28, title, 'title'), _text(16, 46, 'Median latency, lower is better', 'note')]
    y = 60
    for name, rows in panels:
        y += 18
        body.append(_text(16, y, name, 'own'))
        y += 8
        values = sorted(r['median'] for r in rows.values() if r['correct'])
        # One library far behind the rest would flatten every other bar: cut its bar, visibly.
        cut = len(values) > 2 and values[-1] > 3 * values[-2]
        full = values[-2] * 1.25 if cut else max(values, default=1)
        for lib in sorted(rows, key=lambda lib: (not rows[lib]['correct'], rows[lib]['median'])):
            us, own = rows[lib]['median'], 'own' if NAMES.get(lib) == 'serpyco-rs' else ''
            body.append(_text(left - 8, y + 14, NAMES.get(lib, lib), own, 'end'))
            if not rows[lib]['correct']:
                body.append(_text(left, y + 14, 'fails the round trip', 'note'))
            else:
                end = left + max(4, (right - left) * min(us / full, 1))
                body.append(f'<path class="bar {own}" d="M{left} {y + 2}H{end - 4:.1f}q4 0 4 4v8q0 4 -4 4H{left}z"/>')
                if us > full:
                    body.append(f'<path class="bg" d="M{right - 26} {y + 20}l6 -20h5l-6 20z"/>')
                body.append(_text(end + 6, y + 14, _latency(us), own))
            y += 22
        y += 8
    return _svg(width, y + 4, title, body)


def ratios(res):
    """{operation: {library: [latency relative to serpyco-rs, one per benchmark]}}, both dict and bytes."""
    out = {'Load': {}, 'Dump': {}}
    for title, rows in tables(res):
        baseline, libs = order(rows)
        if not baseline or not rows[baseline]['correct']:
            continue
        for lib in libs:
            name = NAMES.get(lib, lib).split(' + ')[0]
            if name != 'serpyco-rs' and rows[lib]['correct']:
                ratio = rows[lib]['median'] / rows[baseline]['median']
                out['Load' if title.startswith('load') else 'Dump'].setdefault(name, []).append(ratio)
    return out


def overview_chart(res):
    """A dot per benchmark: how many times longer than serpyco-rs each library takes."""
    width, left, right = 480, 164, 456
    data = ratios(res)
    values = [r for libs in data.values() for rs in libs.values() for r in rs]
    ticks = [tick * 10**power for power in range(-3, 5) for tick in (1, 2, 5)]
    low = max(tick for tick in ticks if tick <= min([0.5, *values]))
    high = min(tick for tick in ticks if tick >= max([2, *values]))

    def pos(ratio):
        return left + (right - left) * math.log(ratio / low) / math.log(high / low)

    title = 'Latency relative to serpyco-rs'
    body = [
        _text(16, 28, title, 'title'),
        _text(16, 46, 'Each dot is a benchmark; right of 1× is slower. Log scale.', 'note'),
    ]
    y = 60
    for name, libs in data.items():
        y += 18
        body.append(_text(16, y, name, 'own'))
        y += 8
        bottom = y + 26 * len(libs)
        for tick in (t for t in ticks if low <= t <= high):
            line = 'base' if tick == 1 else 'grid'
            body.append(f'<path class="{line}" d="M{pos(tick):.1f} {y}V{bottom}"/>')
            body.append(_text(pos(tick), bottom + 16, f'{tick:g}×', 'note', 'middle'))
        for lib in sorted(libs, key=lambda lib: median(libs[lib])):
            body.append(_text(left - 14, y + 17, lib, '', 'end'))
            body += [
                f'<circle class="dot" cx="{pos(ratio):.1f}" cy="{y + 13}" r="5.5"/>' for ratio in sorted(libs[lib])
            ]
            y += 26
        y = bottom + 24
    return _svg(width, y + 6, title, body)


def draw(res, directory: Path) -> list[tuple[str, str, int]]:
    """Write every chart and return (file name, alt text, width) in README order."""
    groups = dict(tables(res))
    missing = groups.keys() - {group for case in CASES for group in case[2:]}
    if missing:
        raise ValueError(f'Add the new benchmark groups to CASES: {sorted(missing)}')

    directory.mkdir(parents=True, exist_ok=True)
    charts = [('overview.svg', 'Latency of other libraries relative to serpyco-rs', 480, overview_chart(res))]
    for name, title, load, dump in CASES:
        panels = [(op, groups[group]) for op, group in (('Load', load), ('Dump', dump)) if group in groups]
        charts.append((f'{name}.svg', f'Median latency: {title}', 400, case_chart(title, panels)))
    for file, _, _, svg in charts:
        (directory / file).write_text(svg)
    return [chart[:3] for chart in charts]
