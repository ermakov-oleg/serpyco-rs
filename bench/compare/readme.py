"""Builds the README benchmark charts and tables from `bench/compare` results (#273).

`charts TITLE DIR` draws the charts from the pytest-benchmark results in `.benchmarks` into DIR and
prints the markdown that shows them; `section TITLE` prints one platform's tables as a `<details>`
block; `update README DIR` replaces the README block between the markers with the markdown files in
DIR, in file name order.
"""

import platform
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path


START = '<!-- benchmarks:start -->'
END = '<!-- benchmarks:end -->'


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


def charts(title: str, directory: Path) -> str:
    from charts import draw  # needs the bench deps, as `section`
    from graph import aggregate

    # A paragraph per model: 'overview.svg', then 'pulls-dict.svg', 'pulls-json.svg', ...
    paragraphs: dict[str, list[str]] = {}
    for file, alt, width in draw(aggregate(), directory):
        image = f'<img src="{directory.as_posix()}/{file}" alt="{alt}" width="{width}" align="top">'
        paragraphs.setdefault(file.split('-')[0], []).append(image)
    return '\n\n'.join([f'{title}: {machine()}', *map('\n'.join, paragraphs.values())]) + '\n'


def section(title: str) -> str:
    from graph import aggregate, tab  # needs tabulate; `update` runs without the bench deps

    tables = tab(aggregate()).strip('\n')
    body = '\n'.join(f'  {line}' if line else '' for line in tables.splitlines())
    return f'<details>\n  <summary>{title}</summary>\n  {machine()}\n\n{body}\n</details>\n'


def update(readme: Path, sections: Path) -> None:
    text = readme.read_text()
    head, rest = text.split(START, 1)
    _, tail = rest.split(END, 1)
    blocks = '\n'.join(path.read_text() for path in sorted(sections.glob('*.md')))
    readme.write_text(f'{head}{START}\n{blocks}\n{END}{tail}')


if __name__ == '__main__':
    match sys.argv[1:]:
        case ['charts', title, directory]:
            print(charts(title, Path(directory)), end='')
        case ['section', title]:
            print(section(title), end='')
        case ['update', readme, sections]:
            update(Path(readme), Path(sections))
        case _:
            sys.exit(__doc__)
