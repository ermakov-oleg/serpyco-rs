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
# Dev split by object type: none of these is a training root (nor nested in one).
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


SOURCES: dict[str, Callable[[], None]] = {
    'github_rest': vendor_github_rest,
    'webhooks': vendor_github_webhooks,
    'adaptive_cards': vendor_adaptive_cards,
    'stripe': vendor_stripe,
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', choices=sorted(SOURCES))
    SOURCES[parser.parse_args().source]()


if __name__ == '__main__':
    main()
