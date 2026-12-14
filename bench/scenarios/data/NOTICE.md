# Third-party data notice

Vendored training and holdout data for PGO scenarios. Every file is listed in MANIFEST.json with its source, upstream ref, licence and sha256.

<!-- begin github_rest -->
## GitHub REST API examples

Files: `github_rest_issues.jsonl.gz`, `github_rest_pulls.jsonl.gz`, `github_rest_repo.jsonl.gz`,
`holdout/github_rest_commits.jsonl.gz`.

Source: https://github.com/github/rest-api-description at commit `2a0af4bcc7183515b69db7843201f3b3fd08c844`,
file `descriptions/api.github.com/api.github.com.json` (`components.examples`). Licence: MIT.

Modifications: trimmed to example items, re-serialized compact.

```
MIT License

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
```
<!-- end github_rest -->

<!-- begin github_webhooks -->
## GitHub webhook payload examples

Files: `github_webhooks_push.jsonl.gz`, `github_webhooks_issues.jsonl.gz`,
`github_webhooks_pull_request.jsonl.gz`.

Source: https://github.com/octokit/webhooks at commit `aa80c24a3f55354465b8b1438d33dd5602956d0d`,
directory `payload-examples/api.github.com` (`push`, `issues`, `pull_request`). Licence: MIT.

Modifications: one event per line, identical examples dropped, re-serialized compact.

```
The MIT License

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
```
<!-- end github_webhooks -->

<!-- begin adaptive_cards -->
## Adaptive Cards samples

Files: `adaptive_cards.jsonl.gz`, `holdout/adaptive_cards_dev.jsonl.gz` (dev cards: InputsWithValidation, InputFormWithRTL, FlightUpdateTable, WeatherLarge).

Source: https://github.com/microsoft/AdaptiveCards at commit `fe15495477905d2f83b27cb5a4acc8295da5fdc0`,
directory `samples/v1.5/Scenarios`. Licence: MIT.

Modifications: one card per line, re-serialized compact.

```
MIT License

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
```
<!-- end adaptive_cards -->

<!-- begin stripe -->
## Stripe API object fixtures

Files: `stripe.jsonl.gz`, `holdout/stripe_dev.jsonl.gz`.

Source: https://github.com/stripe/openapi at commit `b24b692a59cb9a8f5924a17858b1a138784b8f46`,
file `openapi/fixtures3.json`. Licence: MIT.

Modifications: training documents are list envelopes of fixture objects copied with distinct ids, a few
fields filled from other fixtures and some links expanded, plus the bare fixtures (deterministic, no
randomness). The dev file holds object types absent from training (account, bank_account, person, coupon, refund), as the
bare fixtures and as one-item list envelopes. Re-serialized compact.

```
The MIT License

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
```
<!-- end stripe -->

<!-- begin openalex -->
## OpenAlex works

Files: `openalex_works.jsonl.gz`, `holdout/openalex_ru.jsonl.gz`.

Source: https://api.openalex.org/works, queried on 2026-12-11. Licence: CC0 1.0 (public domain dedication), https://creativecommons.org/publicdomain/zero/1.0/.
OpenAlex is a live API without revisions; the committed files are the snapshot, a re-run may return other works.

Queries:
- `openalex_works.jsonl.gz`: https://api.openalex.org/works?filter=language:ja,publication_year:2024&per_page=10&page=1; https://api.openalex.org/works?filter=language:ja,publication_year:2024&per_page=10&page=2; https://api.openalex.org/works?filter=language:zh,publication_year:2024&per_page=10&page=1; https://api.openalex.org/works?filter=language:zh,publication_year:2024&per_page=10&page=2 (snapshot 2026-12-11)
- `holdout/openalex_ru.jsonl.gz`: https://api.openalex.org/works?filter=language:ru,publication_year:2024&per_page=12&page=1; https://api.openalex.org/works?filter=language:ru,publication_year:2024&per_page=12&page=2; https://api.openalex.org/works?filter=language:ru,publication_year:2024&per_page=12&page=3 (snapshot 2026-12-11)

Modifications: only works whose title contains non-ASCII characters are kept; responses are otherwise
unchanged apart from the removed `meta.notice` (a transient server message), re-serialized compact with raw UTF-8.
<!-- end openalex -->

<!-- begin wikidata -->
## Wikidata entities

Files: `holdout/wikidata_entities.jsonl.gz`.

Source: https://www.wikidata.org/wiki/Special:EntityData/<QID>.json?revision=<REVID>. Licence: CC0 1.0 (public domain dedication), https://creativecommons.org/publicdomain/zero/1.0/.
Pinned revisions: Q7243@2578454846, Q991@2580219843, Q7200@2575163017, Q656@2575795359, Q2280@2578506802, Q1524@2579250469, Q170591@2568326193.

Modifications: labels, descriptions and aliases limited to 36 languages, sitelinks to
16 sites, claims capped per datatype and to at most one statement per property, plus one
somevalue/novalue statement where present, and one reference per statement (values untouched); re-serialized
compact with raw UTF-8.
<!-- end wikidata -->

<!-- begin cyrillic_strings -->
## Cyrillic strings

File: `holdout/cyrillic_strings.jsonl.gz`.

Source: https://api.openalex.org/works, queried on 2026-12-11. Licence: CC0 1.0 (public domain dedication), https://creativecommons.org/publicdomain/zero/1.0/.
OpenAlex is a live API without revisions; the committed file is the snapshot, a re-run may return other works.

Queries: https://api.openalex.org/works?filter=language:ru,publication_year:2023&select=title,abstract_inverted_index&per_page=50&page=1..16 (snapshot 2026-12-11)

Modifications: titles and abstracts (rebuilt from `abstract_inverted_index` by word position) that contain
Cyrillic characters, the first 800 distinct ones, as 4 JSON arrays of
200 strings; raw UTF-8.
<!-- end cyrillic_strings -->

<!-- begin listing_words -->
## Listing vocabulary

File: `listing_words.jsonl.gz`.

Source: written for this repository (generic Russian real-estate vocabulary: street and district names, title
adjectives, description sentences, amenities, first and last names, agency name words). Licence: MIT, same as
this repository. Nothing is copied from any listing site.
<!-- end listing_words -->

<!-- begin openalex_v2 -->
## OpenAlex works, second held-out set

Files: `holdout/openalex_ru_v2.jsonl.gz`.

Source: https://api.openalex.org/works, queried on 2026-12-14. Licence: CC0 1.0 (public domain dedication), https://creativecommons.org/publicdomain/zero/1.0/.
OpenAlex is a live API without revisions; the committed file is the snapshot, a re-run may return other works.

Queries: https://api.openalex.org/works?filter=language:ru,publication_year:2022&per_page=12&page=1; https://api.openalex.org/works?filter=language:ru,publication_year:2022&per_page=12&page=2; https://api.openalex.org/works?filter=language:ru,publication_year:2022&per_page=12&page=3 (snapshot 2026-12-14)

Modifications: only works whose title contains non-ASCII characters are kept; responses are otherwise
unchanged apart from the removed `meta.notice` (a transient server message), re-serialized compact with raw UTF-8.
<!-- end openalex_v2 -->

<!-- begin wikidata_v2 -->
## Wikidata entities, second held-out set

Files: `holdout/wikidata_v2.jsonl.gz`.

Source: https://www.wikidata.org/wiki/Special:EntityData/<QID>.json?revision=<REVID>. Licence: CC0 1.0 (public domain dedication), https://creativecommons.org/publicdomain/zero/1.0/.
Pinned revisions: Q649@2582174356, Q835@2582114706, Q626@2578524821, Q172241@2582125919, Q141336@2534565341, Q7186@2582386119, Q95@2582093666.

Modifications: the same trimming as the first set (languages, sitelinks, claims and references capped);
re-serialized compact with raw UTF-8.
<!-- end wikidata_v2 -->

<!-- begin cyrillic_strings_v2 -->
## Cyrillic strings, second held-out set

File: `holdout/cyrillic_strings_v2.jsonl.gz`.

Source: the works of `holdout/openalex_ru_v2.jsonl.gz` (OpenAlex, queried on 2026-12-14). Licence: CC0 1.0 (public domain dedication), https://creativecommons.org/publicdomain/zero/1.0/.

Modifications: titles and abstracts (rebuilt from `abstract_inverted_index` by word position) that contain
Cyrillic characters, all distinct ones, as 4 JSON arrays of 9 strings; raw UTF-8.
<!-- end cyrillic_strings_v2 -->

<!-- begin wikidata_lexemes_ru -->
## Wikidata lexemes (Russian)

Files: `holdout/wikidata_lexemes_ru.jsonl.gz`.

Source: https://www.wikidata.org/wiki/Special:EntityData/<LID>.json?revision=<REVID>. Licence: CC0 1.0 (public domain dedication), https://creativecommons.org/publicdomain/zero/1.0/.
Pinned revisions: L1415126@2504663448, L1414230@2316429474, L1416997@2321859715, L310766@2314342130, L656138@2236690419, L448252@2434624114, L59518@1821657931, L1508706@2450521060, L448249@2236793874, L54123@2553635834, L6718@2236952414, L301348@2236760034, L448255@2236791949, L2120@2472186047, L705754@2530204587, L34013@2313469808, L579893@2236981563, L18775@2312672033, L448253@2236901615, L4744@2237017976, L1567957@2504589701, L2111@2568027987, L4852@2236794965, L1567358@2514011018, L1567359@2514010778, L1567352@2514011312, L1567350@2514011626, L2119@2397987319, L584583@2468476133, L582822@2502265857.

Modifications: at most 3 statements per property and one reference per
statement (values untouched); one lexeme per line; re-serialized compact with raw UTF-8.
<!-- end wikidata_lexemes_ru -->
