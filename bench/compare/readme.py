"""Replaces this platform's README block with charts and tables of the pytest-benchmark results in the given directory.

Run by `just bench-report`, from the repository root. Blocks of other platforms stay as they are.
"""

import platform
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

from charts import draw
from graph import aggregate, tab


KEY = f'{platform.system()}-{platform.machine()}'.lower()
START = f'<!-- benchmarks:{KEY}:start -->'
END = f'<!-- benchmarks:{KEY}:end -->'
README = Path('README.md')
CHARTS = Path('bench/compare/charts') / KEY


def machine() -> str:
    cpu = platform.processor() or platform.machine()
    if sys.platform == 'darwin':
        cpu = subprocess.run(
            ['sysctl', '-n', 'machdep.cpu.brand_string'], capture_output=True, text=True, check=True
        ).stdout.strip()
    elif Path('/proc/cpuinfo').exists():
        for line in Path('/proc/cpuinfo').read_text().splitlines():
            if line.startswith('model name'):
                cpu = line.split(':', 1)[1].strip()
                break
    return f'serpyco-rs {version("serpyco-rs")} / {platform.system()} {platform.machine()} / {cpu} / Python {platform.python_version()}'


def details(summary: str, body: str) -> str:
    return f'<details>\n  <summary>{summary}</summary>\n\n{body}\n</details>'


def render(res) -> str:
    # A paragraph per document: 'overview.svg', then 'pull-dict.svg', 'pull-json.svg', ...
    paragraphs: dict[str, list[str]] = {}
    for file, alt, width in draw(res, CHARTS):
        image = f'<img src="{CHARTS.as_posix()}/{file}" alt="{alt}" width="{width}" align="top">'
        paragraphs.setdefault(file.split('-')[0], []).append(image)
    # GitHub does not wrap a line of images in a paragraph by itself, and all of them would share rows.
    overview, *cases = ('<p>\n' + '\n'.join(images) + '\n</p>' for images in paragraphs.values())
    tables = '\n'.join(f'  {line}' if line else '' for line in tab(res).strip('\n').splitlines())
    return '\n\n'.join([machine(), overview, details('Charts by case', '\n\n'.join(cases)), details('Tables', tables)])


if __name__ == '__main__':
    text = README.read_text()
    head, rest = text.split(START, 1)
    _, tail = rest.split(END, 1)
    block = render(aggregate(sys.argv[1]))
    README.write_text(f'{head}{START}\n{block}\n{END}{tail}')
    for chart in CHARTS.glob('*.svg'):
        if chart.name not in block:
            chart.unlink()
