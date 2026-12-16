"""One-off dev script: download upstream open data and write the vendored scenario files.

Not used by training or CI. Usage: python bench/scenarios/vendor.py <source>
"""

import argparse
import copy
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

Copyright (c) 2020 GitHub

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

ADAPTIVE_REF = 'fe15495477905d2f83b27cb5a4acc8295da5fdc0'
ADAPTIVE_DIR = 'samples/v1.5/Scenarios'
ADAPTIVE_API = f'https://api.github.com/repos/microsoft/AdaptiveCards/contents/{ADAPTIVE_DIR}?ref={ADAPTIVE_REF}'
ADAPTIVE_RAW = f'https://raw.githubusercontent.com/microsoft/AdaptiveCards/{ADAPTIVE_REF}/{ADAPTIVE_DIR}'
# Dev split by name: `Input.Time`/`Input.Number`, the RTL form, a Table and a large ColumnSet card.
ADAPTIVE_DEV = ('InputsWithValidation', 'InputFormWithRTL', 'FlightUpdateTable', 'WeatherLarge')

ADAPTIVE_MIT = """MIT License

Copyright (c) 2017 Microsoft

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

STRIPE_REF = 'b24b692a59cb9a8f5924a17858b1a138784b8f46'
STRIPE_PATH = 'openapi/fixtures3.json'
STRIPE_URL = f'https://raw.githubusercontent.com/stripe/openapi/{STRIPE_REF}/{STRIPE_PATH}'

STRIPE_MIT = """The MIT License

Copyright (c) 2011- Stripe, Inc. (https://stripe.com)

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
# Dev split by object type: none of these is a training root; training holds such objects only as id stubs.
STRIPE_DEV_TYPES = ('account', 'bank_account', 'person', 'coupon', 'refund')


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
    request = urllib.request.Request(url, headers={'User-Agent': 'serpyco-rs-bench-vendor'})
    with urllib.request.urlopen(request, timeout=60) as resp:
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


def vendor_adaptive_cards() -> None:
    names = sorted(e['name'] for e in json.loads(fetch(ADAPTIVE_API)) if e['name'].endswith('.json'))
    train: list[bytes] = []
    dev: list[bytes] = []
    for name in names:
        doc = compact(json.loads(fetch(f'{ADAPTIVE_RAW}/{name}')))
        (dev if name[: -len('.json')] in ADAPTIVE_DEV else train).append(doc)
    if len(dev) != len(ADAPTIVE_DEV):
        raise RuntimeError(f'dev cards not all found upstream: {ADAPTIVE_DEV}')
    entries = {}
    for rel, docs in (('adaptive_cards.jsonl.gz', train), ('holdout/adaptive_cards_dev.jsonl.gz', dev)):
        raw = write_jsonl(rel, docs)
        print(f'{rel}: {len(docs)} docs, {len(raw)} bytes raw')  # noqa: T201
        entries[rel] = {
            'source': f'microsoft/AdaptiveCards {ADAPTIVE_DIR}',
            'upstream_ref': ADAPTIVE_REF,
            'licence': 'MIT',
            'sha256': hashlib.sha256(raw).hexdigest(),
        }
    update_manifest(entries)
    update_notice(
        'adaptive_cards',
        f"""## Adaptive Cards samples

Files: `adaptive_cards.jsonl.gz`, `holdout/adaptive_cards_dev.jsonl.gz` (dev cards: {', '.join(ADAPTIVE_DEV)}).

Source: https://github.com/microsoft/AdaptiveCards at commit `{ADAPTIVE_REF}`,
directory `{ADAPTIVE_DIR}`. Licence: MIT.

Modifications: one card per line, re-serialized compact.

```
{ADAPTIVE_MIT.rstrip()}
```""",
    )


def _vary(obj: dict[str, Any], i: int) -> dict[str, Any]:
    """Copy of a fixture object with a distinct id (the last two chars replaced)."""
    o = copy.deepcopy(obj)
    o['id'] = f'{o["id"][:-2]}{i:02d}'
    return o


def _stripe_list(url: str, items: list[Any]) -> dict[str, Any]:
    return {'object': 'list', 'data': items, 'has_more': len(items) >= 10, 'url': url}


def stripe_training_docs(fx: dict[str, Any]) -> list[dict[str, Any]]:
    """List envelopes of varied fixture objects (distinct ids, expanded/collapsed links) plus the bare fixtures."""
    cus, ch, pi, prod, price = fx['customer'], fx['charge'], fx['payment_intent'], fx['product'], fx['price']
    txn, pm, disc, deleted_cus = fx['balance_transaction'], fx['payment_method'], fx['discount'], fx['deleted_customer']

    customers = []
    for i in range(12):
        c = _vary(cus, i)
        if i % 3 == 1:
            c['address'] = pm['billing_details']['address']
            c['email'], c['phone'], c['name'] = (
                pm['billing_details']['email'],
                pm['billing_details']['phone'],
                'Jenny Rosen',
            )
            c['metadata'] = pm['metadata']
            c['discount'] = disc
        if i % 4 == 3:
            c['discount'] = None
            c['preferred_locales'] = ['en', 'fr']
        customers.append(c)

    charges = []
    for i in range(15):
        c = _vary(ch, i)
        if i % 3 == 0:
            c['customer'] = cus['id']
        elif i % 3 == 1:
            c['customer'] = customers[i % len(customers)]
        if i % 5 == 2:
            c['customer'] = deleted_cus
        if i % 2:
            c['balance_transaction'] = _vary(txn, i)
        if i % 4 == 0:
            c['payment_intent'] = pi['id']
        charges.append(c)

    intents = []
    for i in range(10):
        p = _vary(pi, i)
        if i % 2:
            p['payment_method'] = _vary(pm, i)
            p['latest_charge'] = ch['id']
        if i % 3 == 2:
            p['latest_charge'] = _vary(ch, i)
            p['customer'] = cus['id']
        intents.append(p)

    products, prices = [], []
    for i in range(15):
        pr = _vary(prod, i)
        if i % 3 == 0:
            pr['default_price'] = _vary(price, i)
        if i % 4 == 1:
            pr['images'] = ['https://example.com/t-shirt.png']
            pr['marketing_features'] = [{'name': 'Organic cotton'}]
        products.append(pr)
    for i in range(20):
        p = _vary(price, i)
        if i % 4 == 0:
            p['product'] = products[i % len(products)]
        elif i % 7 == 3:
            p['product'] = fx['deleted_product']
        if i % 5 == 4:
            p['type'], p['recurring'], p['unit_amount'], p['unit_amount_decimal'] = 'one_time', None, 1099, '1099'
        prices.append(p)

    return [
        _stripe_list('/v1/customers', customers),
        _stripe_list('/v1/charges', charges),
        _stripe_list('/v1/payment_intents', intents),
        _stripe_list('/v1/products', products),
        _stripe_list('/v1/prices', prices),
        _stripe_list('/v1/balance_transactions', [_vary(txn, i) for i in range(10)]),
        cus,
        ch,
        pi,
        prod,
        price,
        txn,
        pm,
    ]


def vendor_stripe() -> None:
    fx = json.loads(fetch(STRIPE_URL))['resources']
    train = stripe_training_docs(fx)
    dev = [_stripe_list(f'/v1/{t}s', [fx[t]]) for t in STRIPE_DEV_TYPES] + [fx[t] for t in STRIPE_DEV_TYPES]
    entries = {}
    for rel, docs in (('stripe.jsonl.gz', train), ('holdout/stripe_dev.jsonl.gz', dev)):
        raw = write_jsonl(rel, [compact(d) for d in docs])
        print(f'{rel}: {len(docs)} docs, {len(raw)} bytes raw')  # noqa: T201
        entries[rel] = {
            'source': f'stripe/openapi {STRIPE_PATH}',
            'upstream_ref': STRIPE_REF,
            'licence': 'MIT',
            'sha256': hashlib.sha256(raw).hexdigest(),
        }
    update_manifest(entries)
    update_notice(
        'stripe',
        f"""## Stripe API object fixtures

Files: `stripe.jsonl.gz`, `holdout/stripe_dev.jsonl.gz`.

Source: https://github.com/stripe/openapi at commit `{STRIPE_REF}`,
file `{STRIPE_PATH}`. Licence: MIT.

Modifications: training documents are list envelopes of fixture objects copied with distinct ids, a few
fields filled from other fixtures and some links expanded, plus the bare fixtures (deterministic, no
randomness). The dev file holds object types absent from training ({', '.join(STRIPE_DEV_TYPES)}), as the
bare fixtures and as one-item list envelopes. Re-serialized compact.

```
{STRIPE_MIT.rstrip()}
```""",
    )


OPENALEX_API = 'https://api.openalex.org/works'
OPENALEX_SNAPSHOT = '2026-12-11'
# The API is live with no revisions: a re-run may return other works, so the committed files are the snapshot.
OPENALEX_QUERIES = {
    'openalex_works.jsonl.gz': [
        f'filter=language:{lang},publication_year:2024&per_page=10&page={page}'
        for lang in ('ja', 'zh')
        for page in (1, 2)
    ],
    'holdout/openalex_ru.jsonl.gz': [
        f'filter=language:ru,publication_year:2024&per_page=12&page={page}' for page in (1, 2, 3)
    ],
}

WIKIDATA_URL = 'https://www.wikidata.org/wiki/Special:EntityData/{qid}.json?revision={rev}'
WIKIDATA_REVISIONS = {
    'Q7243': 2578454846,
    'Q991': 2580219843,
    'Q7200': 2575163017,
    'Q656': 2575795359,
    'Q2280': 2578506802,
    'Q1524': 2579250469,
    'Q170591': 2568326193,
}
WIKIDATA_LANGUAGES = [
    'en',
    'fr',
    'it',
    'es',
    'ru',
    'ar',
    'ba',
    'be',
    'bg',
    'cs',
    'de',
    'el',
    'fa',
    'he',
    'hi',
    'hy',
    'ja',
    'ka',
    'kk',
    'ko',
    'ky',
    'mk',
    'mn',
    'os',
    'pl',
    'sah',
    'sr',
    'tg',
    'tr',
    'tt',
    'uk',
    'vi',
    'zh',
    'ce',
    'be-tarask',
    'cv',
]
WIKIDATA_SITES = [
    'bewiki',
    'commonswiki',
    'dewiki',
    'elwiki',
    'enwiki',
    'frwiki',
    'hewiki',
    'jawiki',
    'kkwiki',
    'kowiki',
    'ruwiki',
    'ruwikiquote',
    'ruwikisource',
    'ttwiki',
    'ukwiki',
    'zhwiki',
]
WIKIDATA_MAX_STATEMENTS_PER_PROPERTY = 1
WIKIDATA_MAX_REFERENCES = 1
# Per-datatype property caps; datatypes not listed (time, quantity, monolingualtext, globe-coordinate) are kept whole.
WIKIDATA_MAX_PROPERTIES = {'external-id': 4, 'wikibase-item': 30, 'string': 4, 'url': 3, 'commonsMedia': 3}

CC0_NOTE = 'Licence: CC0 1.0 (public domain dedication), https://creativecommons.org/publicdomain/zero/1.0/.'


def has_non_ascii(text: str | None) -> bool:
    return any(ord(ch) > 127 for ch in text or '')


def vendor_openalex() -> None:
    entries = {}
    refs = []
    for rel, queries in OPENALEX_QUERIES.items():
        docs = []
        for query in queries:
            url = f'{OPENALEX_API}?{query}'
            doc = json.loads(fetch(url))
            doc['meta'].pop('notice', None)
            doc['results'] = [w for w in doc['results'] if has_non_ascii(w['title'])]
            docs.append(compact(doc))
        raw = write_jsonl(rel, docs)
        print(f'{rel}: {len(docs)} docs, {len(raw)} bytes raw')  # noqa: T201
        upstream_ref = f'{"; ".join(f"{OPENALEX_API}?{q}" for q in queries)} (snapshot {OPENALEX_SNAPSHOT})'
        refs.append((rel, upstream_ref))
        entries[rel] = {
            'source': 'OpenAlex API /works',
            'upstream_ref': upstream_ref,
            'licence': 'CC0-1.0',
            'sha256': hashlib.sha256(raw).hexdigest(),
        }
    update_manifest(entries)
    update_notice(
        'openalex',
        f"""## OpenAlex works

Files: {', '.join(f'`{rel}`' for rel in OPENALEX_QUERIES)}.

Source: https://api.openalex.org/works, queried on {OPENALEX_SNAPSHOT}. {CC0_NOTE}
OpenAlex is a live API without revisions; the committed files are the snapshot, a re-run may return other works.

Queries:
{chr(10).join(f'- `{rel}`: {ref}' for rel, ref in refs)}

Modifications: only works whose title contains non-ASCII characters are kept; responses are otherwise
unchanged apart from the removed `meta.notice` (a transient server message), re-serialized compact with raw UTF-8.""",
    )


OPENALEX_V2_FILE = 'holdout/openalex_ru_v2.jsonl.gz'
OPENALEX_V2_QUERIES = [f'filter=language:ru,publication_year:2022&per_page=12&page={page}' for page in (1, 2, 3)]
OPENALEX_V2_SNAPSHOT = '2026-12-14'


def vendor_openalex_v2() -> None:
    docs = []
    for query in OPENALEX_V2_QUERIES:
        doc = json.loads(fetch(f'{OPENALEX_API}?{query}'))
        doc['meta'].pop('notice', None)
        doc['results'] = [w for w in doc['results'] if has_non_ascii(w['title'])]
        docs.append(compact(doc))
    raw = write_jsonl(OPENALEX_V2_FILE, docs)
    print(f'{OPENALEX_V2_FILE}: {len(docs)} docs, {len(raw)} bytes raw')  # noqa: T201
    upstream_ref = f'{"; ".join(f"{OPENALEX_API}?{q}" for q in OPENALEX_V2_QUERIES)} (snapshot {OPENALEX_V2_SNAPSHOT})'
    update_manifest(
        {
            OPENALEX_V2_FILE: {
                'source': 'OpenAlex API /works',
                'upstream_ref': upstream_ref,
                'licence': 'CC0-1.0',
                'sha256': hashlib.sha256(raw).hexdigest(),
            }
        }
    )
    update_notice(
        'openalex_v2',
        f"""## OpenAlex works, second held-out set

Files: `{OPENALEX_V2_FILE}`.

Source: https://api.openalex.org/works, queried on {OPENALEX_V2_SNAPSHOT}. {CC0_NOTE}
OpenAlex is a live API without revisions; the committed file is the snapshot, a re-run may return other works.

Queries: {upstream_ref}

Modifications: only works whose title contains non-ASCII characters are kept; responses are otherwise
unchanged apart from the removed `meta.notice` (a transient server message), re-serialized compact with raw UTF-8.""",
    )


CYRILLIC_STRINGS_PAGES = [
    f'filter=language:ru,publication_year:2023&select=title,abstract_inverted_index&per_page=50&page={page}'
    for page in range(1, 17)
]
CYRILLIC_STRINGS_DOCS = 4
CYRILLIC_STRINGS_PER_DOC = 200


def has_cyrillic(text: str) -> bool:
    return any('\u0400' <= ch <= '\u04ff' for ch in text)


def abstract_text(inverted: dict[str, list[int]] | None) -> str:
    words = sorted((pos, word) for word, positions in (inverted or {}).items() for pos in positions)
    return ' '.join(word for _, word in words)


def vendor_cyrillic_strings() -> None:
    strings: list[str] = []
    seen: set[str] = set()
    for query in CYRILLIC_STRINGS_PAGES:
        for work in json.loads(fetch(f'{OPENALEX_API}?{query}'))['results']:
            for text in (work['title'] or '', abstract_text(work['abstract_inverted_index'])):
                if has_cyrillic(text) and text not in seen:
                    seen.add(text)
                    strings.append(text)
    need = CYRILLIC_STRINGS_DOCS * CYRILLIC_STRINGS_PER_DOC
    if len(strings) < need:
        raise RuntimeError(f'only {len(strings)} Cyrillic strings fetched, need {need}')
    n = CYRILLIC_STRINGS_PER_DOC
    docs = [compact(strings[i * n : (i + 1) * n]) for i in range(CYRILLIC_STRINGS_DOCS)]
    rel = 'holdout/cyrillic_strings.jsonl.gz'
    raw = write_jsonl(rel, docs)
    print(f'{rel}: {len(docs)} docs, {len(raw)} bytes raw ({len(strings)} strings fetched)')  # noqa: T201
    first, last = CYRILLIC_STRINGS_PAGES[0], CYRILLIC_STRINGS_PAGES[-1].rsplit('=', 1)[1]
    upstream_ref = f'{OPENALEX_API}?{first}..{last} (snapshot {OPENALEX_SNAPSHOT})'
    update_manifest(
        {
            rel: {
                'source': 'OpenAlex API /works',
                'upstream_ref': upstream_ref,
                'licence': 'CC0-1.0',
                'sha256': hashlib.sha256(raw).hexdigest(),
            }
        }
    )
    update_notice(
        'cyrillic_strings',
        f"""## Cyrillic strings

File: `{rel}`.

Source: https://api.openalex.org/works, queried on {OPENALEX_SNAPSHOT}. {CC0_NOTE}
OpenAlex is a live API without revisions; the committed file is the snapshot, a re-run may return other works.

Queries: {upstream_ref}

Modifications: titles and abstracts (rebuilt from `abstract_inverted_index` by word position) that contain
Cyrillic characters, the first {need} distinct ones, as {CYRILLIC_STRINGS_DOCS} JSON arrays of
{CYRILLIC_STRINGS_PER_DOC} strings; raw UTF-8.""",
    )


CYRILLIC_STRINGS_V2_FILE = 'holdout/cyrillic_strings_v2.jsonl.gz'
CYRILLIC_STRINGS_V2_DOCS = 4


def vendor_cyrillic_strings_v2() -> None:
    """Titles and abstracts of the `openalex_ru_v2` works only, read back from the vendored file."""
    strings: list[str] = []
    seen: set[str] = set()
    with gzip.open(DATA_DIR / OPENALEX_V2_FILE, 'rb') as f:
        for line in f:
            for work in json.loads(line)['results']:
                for text in (work['title'] or '', abstract_text(work['abstract_inverted_index'])):
                    if has_cyrillic(text) and text not in seen:
                        seen.add(text)
                        strings.append(text)
    n = len(strings) // CYRILLIC_STRINGS_V2_DOCS
    docs = [compact(strings[i * n : (i + 1) * n]) for i in range(CYRILLIC_STRINGS_V2_DOCS)]
    raw = write_jsonl(CYRILLIC_STRINGS_V2_FILE, docs)
    print(f'{CYRILLIC_STRINGS_V2_FILE}: {len(docs)} docs of {n} strings, {len(raw)} bytes raw')  # noqa: T201
    upstream_ref = f'derived from {OPENALEX_V2_FILE} (snapshot {OPENALEX_V2_SNAPSHOT})'
    update_manifest(
        {
            CYRILLIC_STRINGS_V2_FILE: {
                'source': 'OpenAlex API /works',
                'upstream_ref': upstream_ref,
                'licence': 'CC0-1.0',
                'sha256': hashlib.sha256(raw).hexdigest(),
            }
        }
    )
    update_notice(
        'cyrillic_strings_v2',
        f"""## Cyrillic strings, second held-out set

File: `{CYRILLIC_STRINGS_V2_FILE}`.

Source: the works of `{OPENALEX_V2_FILE}` (OpenAlex, queried on {OPENALEX_V2_SNAPSHOT}). {CC0_NOTE}

Modifications: titles and abstracts (rebuilt from `abstract_inverted_index` by word position) that contain
Cyrillic characters, all distinct ones, as {CYRILLIC_STRINGS_V2_DOCS} JSON arrays of {n} strings; raw UTF-8.""",
    )


def wikidata_trim(entity: dict[str, Any]) -> None:
    entity['labels'] = {k: v for k, v in entity['labels'].items() if k in WIKIDATA_LANGUAGES}
    entity['descriptions'] = {k: v for k, v in entity['descriptions'].items() if k in WIKIDATA_LANGUAGES}
    entity['aliases'] = {k: v for k, v in entity['aliases'].items() if k in WIKIDATA_LANGUAGES}
    entity['sitelinks'] = {k: v for k, v in entity['sitelinks'].items() if k in WIKIDATA_SITES}

    def has_unknown_snak(stmt: dict[str, Any]) -> bool:
        snaks = [stmt['mainsnak'], *(sn for v in stmt.get('qualifiers', {}).values() for sn in v)]
        return any(sn['snaktype'] != 'value' for sn in snaks)

    claims: dict[str, Any] = {}
    seen: dict[str, int] = {}
    for pid, stmts in entity['claims'].items():
        datatype = stmts[0]['mainsnak']['datatype']
        seen[datatype] = seen.get(datatype, 0) + 1
        if seen[datatype] > WIKIDATA_MAX_PROPERTIES.get(datatype, 10**9):
            continue
        kept = stmts[:WIKIDATA_MAX_STATEMENTS_PER_PROPERTY]
        # Also keep one statement with a somevalue/novalue snak, so every snak kind stays covered.
        if not any(map(has_unknown_snak, kept)):
            kept += [s for s in stmts if has_unknown_snak(s)][:1]
        for s in kept:
            if 'references' in s:
                s['references'] = s['references'][:WIKIDATA_MAX_REFERENCES]
        claims[pid] = kept
    entity['claims'] = claims


def wikidata_docs(revisions: dict[str, int], trim: Callable[[dict[str, Any]], None]) -> list[bytes]:
    docs = []
    for qid, rev in revisions.items():
        doc = json.loads(fetch(WIKIDATA_URL.format(qid=qid, rev=rev)))
        for entity in doc['entities'].values():
            if entity['lastrevid'] != rev:
                raise RuntimeError(f'{qid}: got revision {entity["lastrevid"]}, pinned {rev}')
            trim(entity)
        docs.append(compact(doc))
    return docs


def vendor_wikidata() -> None:
    docs = wikidata_docs(WIKIDATA_REVISIONS, wikidata_trim)
    rel = 'holdout/wikidata_entities.jsonl.gz'
    raw = write_jsonl(rel, docs)
    print(f'{rel}: {len(docs)} docs, {len(raw)} bytes raw')  # noqa: T201
    revisions = ', '.join(f'{q}@{r}' for q, r in WIKIDATA_REVISIONS.items())
    update_manifest(
        {
            rel: {
                'source': 'Wikidata Special:EntityData',
                'upstream_ref': f'{WIKIDATA_URL} with {revisions}',
                'licence': 'CC0-1.0',
                'sha256': hashlib.sha256(raw).hexdigest(),
            }
        }
    )
    update_notice(
        'wikidata',
        f"""## Wikidata entities

Files: `{rel}`.

Source: https://www.wikidata.org/wiki/Special:EntityData/<QID>.json?revision=<REVID>. {CC0_NOTE}
Pinned revisions: {revisions}.

Modifications: labels, descriptions and aliases limited to {len(WIKIDATA_LANGUAGES)} languages, sitelinks to
{len(WIKIDATA_SITES)} sites, claims capped per datatype and to at most one statement per property, plus one
somevalue/novalue statement where present, and one reference per statement (values untouched); re-serialized
compact with raw UTF-8.""",
    )


WIKIDATA_V2_FILE = 'holdout/wikidata_v2.jsonl.gz'
# City, person, river, film, organisation, scientist, company: none of them is in WIKIDATA_REVISIONS.
WIKIDATA_V2_REVISIONS = {
    'Q649': 2582174356,
    'Q835': 2582114706,
    'Q626': 2578524821,
    'Q172241': 2582125919,
    'Q141336': 2534565341,
    'Q7186': 2582386119,
    'Q95': 2582093666,
}


def vendor_wikidata_v2() -> None:
    docs = wikidata_docs(WIKIDATA_V2_REVISIONS, wikidata_trim)
    raw = write_jsonl(WIKIDATA_V2_FILE, docs)
    print(f'{WIKIDATA_V2_FILE}: {len(docs)} docs, {len(raw)} bytes raw')  # noqa: T201
    revisions = ', '.join(f'{q}@{r}' for q, r in WIKIDATA_V2_REVISIONS.items())
    update_manifest(
        {
            WIKIDATA_V2_FILE: {
                'source': 'Wikidata Special:EntityData',
                'upstream_ref': f'{WIKIDATA_URL} with {revisions}',
                'licence': 'CC0-1.0',
                'sha256': hashlib.sha256(raw).hexdigest(),
            }
        }
    )
    update_notice(
        'wikidata_v2',
        f"""## Wikidata entities, second held-out set

Files: `{WIKIDATA_V2_FILE}`.

Source: https://www.wikidata.org/wiki/Special:EntityData/<QID>.json?revision=<REVID>. {CC0_NOTE}
Pinned revisions: {revisions}.

Modifications: the same trimming as the first set (languages, sitelinks, claims and references capped);
re-serialized compact with raw UTF-8.""",
    )


WIKIDATA_LEXEMES_FILE = 'holdout/wikidata_lexemes_ru.jsonl.gz'
# Russian (Q7737) nouns, verbs and adjectives with forms and at least one sense.
WIKIDATA_LEXEME_REVISIONS = {
    'L1415126': 2504663448,
    'L1414230': 2316429474,
    'L1416997': 2321859715,
    'L310766': 2314342130,
    'L656138': 2236690419,
    'L448252': 2434624114,
    'L59518': 1821657931,
    'L1508706': 2450521060,
    'L448249': 2236793874,
    'L54123': 2553635834,
    'L6718': 2236952414,
    'L301348': 2236760034,
    'L448255': 2236791949,
    'L2120': 2472186047,
    'L705754': 2530204587,
    'L34013': 2313469808,
    'L579893': 2236981563,
    'L18775': 2312672033,
    'L448253': 2236901615,
    'L4744': 2237017976,
    'L1567957': 2504589701,
    'L2111': 2568027987,
    'L4852': 2236794965,
    'L1567358': 2514011018,
    'L1567359': 2514010778,
    'L1567352': 2514011312,
    'L1567350': 2514011626,
    'L2119': 2397987319,
    'L584583': 2468476133,
    'L582822': 2502265857,
}
WIKIDATA_LEXEME_MAX_STATEMENTS_PER_PROPERTY = 3


def lexeme_trim(lexeme: dict[str, Any]) -> None:
    def trim_claims(claims: dict[str, Any]) -> None:
        for pid, stmts in claims.items():
            claims[pid] = stmts[:WIKIDATA_LEXEME_MAX_STATEMENTS_PER_PROPERTY]
            for st in claims[pid]:
                if 'references' in st:
                    st['references'] = st['references'][:WIKIDATA_MAX_REFERENCES]

    trim_claims(lexeme['claims'])
    for part in (*lexeme['forms'], *lexeme['senses']):
        trim_claims(part['claims'])


def vendor_wikidata_lexemes_ru() -> None:
    docs = wikidata_docs(WIKIDATA_LEXEME_REVISIONS, lexeme_trim)
    raw = write_jsonl(WIKIDATA_LEXEMES_FILE, docs)
    print(f'{WIKIDATA_LEXEMES_FILE}: {len(docs)} docs, {len(raw)} bytes raw')  # noqa: T201
    revisions = ', '.join(f'{q}@{r}' for q, r in WIKIDATA_LEXEME_REVISIONS.items())
    update_manifest(
        {
            WIKIDATA_LEXEMES_FILE: {
                'source': 'Wikidata Special:EntityData (lexemes)',
                'upstream_ref': f'{WIKIDATA_URL} with {revisions}',
                'licence': 'CC0-1.0',
                'sha256': hashlib.sha256(raw).hexdigest(),
            }
        }
    )
    update_notice(
        'wikidata_lexemes_ru',
        f"""## Wikidata lexemes (Russian)

Files: `{WIKIDATA_LEXEMES_FILE}`.

Source: https://www.wikidata.org/wiki/Special:EntityData/<LID>.json?revision=<REVID>. {CC0_NOTE}
Pinned revisions: {revisions}.

Modifications: at most {WIKIDATA_LEXEME_MAX_STATEMENTS_PER_PROPERTY} statements per property and one reference per
statement (values untouched); one lexeme per line; re-serialized compact with raw UTF-8.""",
    )


SOURCES: dict[str, Callable[[], None]] = {
    'github_rest': vendor_github_rest,
    'webhooks': vendor_github_webhooks,
    'adaptive_cards': vendor_adaptive_cards,
    'stripe': vendor_stripe,
    'openalex': vendor_openalex,
    'wikidata': vendor_wikidata,
    'cyrillic_strings': vendor_cyrillic_strings,
    'openalex_v2': vendor_openalex_v2,
    'wikidata_v2': vendor_wikidata_v2,
    'wikidata_lexemes_ru': vendor_wikidata_lexemes_ru,
    'cyrillic_strings_v2': vendor_cyrillic_strings_v2,
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', choices=sorted(SOURCES))
    SOURCES[parser.parse_args().source]()


if __name__ == '__main__':
    main()
