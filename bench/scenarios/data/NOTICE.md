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
