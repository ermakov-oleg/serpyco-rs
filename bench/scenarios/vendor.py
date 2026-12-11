"""One-off dev script: download upstream open data and write the vendored scenario files.

Not used by training or CI. Usage: python bench/scenarios/vendor.py <source>
"""

import argparse
import gzip
import hashlib
import io
import json
import sys
import urllib.request
from collections.abc import Callable
from itertools import cycle, islice
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from serpyco_rs import Serializer  # noqa: E402

from bench.scenarios import _github_rest_models as gh  # noqa: E402


DATA_DIR = Path(__file__).parent / 'data'
MANIFEST = DATA_DIR / 'MANIFEST.json'
NOTICE = DATA_DIR / 'NOTICE.md'

GITHUB_REF = '2a0af4bcc7183515b69db7843201f3b3fd08c844'
GITHUB_PATH = 'descriptions/api.github.com/api.github.com.json'
GITHUB_URL = f'https://raw.githubusercontent.com/github/rest-api-description/{GITHUB_REF}/{GITHUB_PATH}'

GITHUB_MIT = """MIT License

Copyright (c) GitHub, Inc.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

WEBHOOKS_MIT = """The MIT License

Copyright (c) 2018 Gregor Martynus

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.
"""

WEBHOOKS_REF = 'aa80c24a3f55354465b8b1438d33dd5602956d0d'
WEBHOOKS_DIR = 'payload-examples/api.github.com'
WEBHOOKS_EVENTS = ('push', 'issues', 'pull_request')
WEBHOOKS_RAW = f'https://raw.githubusercontent.com/octokit/webhooks/{WEBHOOKS_REF}'
WEBHOOKS_TREE = f'https://api.github.com/repos/octokit/webhooks/git/trees/{WEBHOOKS_REF}?recursive=1'


def compact(value: Any) -> bytes:
    # json.loads/dumps keep the upstream object key order.
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()


def write_jsonl(rel_path: str, docs: list[bytes]) -> bytes:
    raw = b''.join(d + b'\n' for d in docs)
    path = DATA_DIR / rel_path
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    with gzip.GzipFile(filename='', fileobj=buf, mode='wb', mtime=0, compresslevel=9) as f:
        f.write(raw)
    path.write_bytes(buf.getvalue())
    return raw


def update_manifest(entries: dict[str, dict[str, str]]) -> None:
    manifest = json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {}
    manifest.update(entries)
    MANIFEST.write_text(json.dumps(dict(sorted(manifest.items())), indent=2) + '\n')


def update_notice(marker: str, section: str) -> None:
    begin, end = f'<!-- begin {marker} -->', f'<!-- end {marker} -->'
    text = NOTICE.read_text()
    block = f'{begin}\n{section.rstrip()}\n{end}\n'
    if begin in text:
        head, rest = text.split(begin, 1)
        tail = rest.split(end, 1)[1].lstrip('\n')
        text = head + block + ('\n' + tail if tail else '')
    else:
        text = text.rstrip('\n') + '\n\n' + block
    NOTICE.write_text(text)


def github_examples() -> dict[str, Any]:
    return json.loads(fetch(GITHUB_URL))['components']['examples']


def harvest(examples: dict[str, Any], item_type: Any, names: set[str]) -> list[dict[str, Any]]:
    """Distinct example objects (top-level, list items or search `items`) that load as item_type."""
    ser = Serializer(item_type)
    out: list[dict[str, Any]] = []
    seen: set[bytes] = set()
    for name in sorted(names):
        value = examples[name].get('value')
        if isinstance(value, list):
            candidates = value
        elif isinstance(value, dict):
            candidates = [value, *(value.get('items') or [])]
        else:
            candidates = []
        for item in candidates:
            if not isinstance(item, dict):
                continue
            key = json.dumps(item, sort_keys=True).encode()
            if key in seen:
                continue
            try:
                ser.load(item)
            except Exception:
                continue
            seen.add(key)
            out.append(item)
    return out


def pages(items: list[dict[str, Any]], sizes: list[int]) -> list[bytes]:
    """List responses of the given lengths; items are cycled, so a page mixes distinct items."""
    it = cycle(items)
    return [compact(list(islice(it, n))) for n in sizes]


def vendor_github_rest() -> None:
    examples = github_examples()
    sources: dict[str, tuple[Any, set[str], Callable[[list[dict[str, Any]]], list[bytes]]]] = {
        'github_rest_issues.jsonl.gz': (
            gh.Issue,
            {
                'issue-items',
                'issue-with-repo-items',
                'issue',
                'issue-with-pinned-comment',
                'issue-search-result-item-paginated',
            },
            lambda items: pages(items, [30, 25, 20, 7]),
        ),
        'github_rest_pulls.jsonl.gz': (
            gh.PullRequestSimple,
            {'pull-request-simple-items', 'pull-request-simple', 'pull-request', 'pull-request-review-request'},
            lambda items: pages(items, [30, 25, 20, 7]),
        ),
        'github_rest_repo.jsonl.gz': (
            gh.FullRepository,
            {
                'full-repository',
                'full-repository-default-response',
                'team-repository-alternative-response-with-repository-permissions',
                'team-repository-alternative-response-with-extra-repository-information',
                'repository-items-default-response',
            },
            lambda items: [compact(i) for i in items],
        ),
        'holdout/github_rest_commits.jsonl.gz': (
            gh.Commit,
            {'commit-items', 'commit', 'commit-search-result-item-paginated'},
            lambda items: pages(items, [30, 25, 20, 5]),
        ),
    }
    entries = {}
    for rel, (item_type, names, build) in sources.items():
        items = harvest(examples, item_type, names)
        docs = build(items)
        raw = write_jsonl(rel, docs)
        print(f'{rel}: {len(items)} distinct items, {len(docs)} docs, {len(raw)} bytes raw')  # noqa: T201
        entries[rel] = {
            'source': f'github/rest-api-description {GITHUB_PATH} (components.examples)',
            'upstream_ref': GITHUB_REF,
            'licence': 'MIT',
            'sha256': hashlib.sha256(raw).hexdigest(),
        }
    update_manifest(entries)
    update_notice(
        'github_rest',
        f"""## GitHub REST API examples

Files: `github_rest_issues.jsonl.gz`, `github_rest_pulls.jsonl.gz`, `github_rest_repo.jsonl.gz`,
`holdout/github_rest_commits.jsonl.gz`.

Source: https://github.com/github/rest-api-description at commit `{GITHUB_REF}`,
file `{GITHUB_PATH}` (`components.examples`). Licence: MIT.

Modifications: trimmed to example items, re-serialized compact.

```
{GITHUB_MIT.rstrip()}
```""",
    )


def fetch(url: str) -> bytes:
    with urllib.request.urlopen(url) as resp:
        return resp.read()


def vendor_github_webhooks() -> None:
    tree = json.loads(fetch(WEBHOOKS_TREE))
    if tree.get('truncated'):
        raise RuntimeError('octokit/webhooks tree listing is truncated')
    paths = sorted(e['path'] for e in tree['tree'] if e['type'] == 'blob')
    entries = {}
    for event in WEBHOOKS_EVENTS:
        prefix = f'{WEBHOOKS_DIR}/{event}/'
        seen: set[bytes] = set()
        docs: list[bytes] = []
        files = [p for p in paths if p.startswith(prefix) and p.endswith('.json')]
        for path in files:
            value = json.loads(fetch(f'{WEBHOOKS_RAW}/{path}'))
            key = json.dumps(value, sort_keys=True).encode()
            if key not in seen:
                seen.add(key)
                docs.append(compact(value))
        rel = f'github_webhooks_{event}.jsonl.gz'
        raw = write_jsonl(rel, docs)
        print(f'{rel}: {len(files)} files, {len(docs)} distinct docs, {len(raw)} bytes raw')  # noqa: T201
        entries[rel] = {
            'source': f'octokit/webhooks {WEBHOOKS_DIR}/{event}',
            'upstream_ref': WEBHOOKS_REF,
            'licence': 'MIT',
            'sha256': hashlib.sha256(raw).hexdigest(),
        }
    update_manifest(entries)
    update_notice(
        'github_webhooks',
        f"""## GitHub webhook payload examples

Files: `github_webhooks_push.jsonl.gz`, `github_webhooks_issues.jsonl.gz`,
`github_webhooks_pull_request.jsonl.gz`.

Source: https://github.com/octokit/webhooks at commit `{WEBHOOKS_REF}`,
directory `{WEBHOOKS_DIR}` (`push`, `issues`, `pull_request`). Licence: MIT.

Modifications: one event per line, identical examples dropped, re-serialized compact.

```
{WEBHOOKS_MIT.rstrip()}
```""",
    )


SOURCES: dict[str, Callable[[], None]] = {
    'github_rest': vendor_github_rest,
    'webhooks': vendor_github_webhooks,
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', choices=sorted(SOURCES))
    SOURCES[parser.parse_args().source]()


if __name__ == '__main__':
    main()
