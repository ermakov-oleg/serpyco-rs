"""PGO training run (`pgo-command` in pyproject.toml).

A script rather than an inline pytest command: maturin runs the command through
`cmd /C` on Windows, which mangles the quotes a `-k "..."` expression needs.

Runs a fixed number of iterations per bench (bench/pgo_fixed.py) so the profile is
reproducible, sharded over PGO_TRAIN_JOBS processes (default: CPU count).
"""

import os
import subprocess
import sys


# The codec (bytes) benches must stay listed: code left out of the profile is
# compiled as cold, worth -21%..-35% on the codec path.
BENCHES = [
    'bench/test_encoders.py',
    'bench/test_codec_encoders.py',
    'bench/test_flatten.py',
    'bench/test_full.py',
    'bench/compare/test_github_issue.py',
    'bench/compare/test_github_issue_bytes.py',
]

if __name__ == '__main__':
    jobs = max(1, int(os.environ.get('PGO_TRAIN_JOBS') or os.cpu_count() or 1))
    procs = [
        subprocess.Popen(
            [
                sys.executable,
                '-m',
                'pytest',
                *BENCHES,
                '-k',
                'not mashumaro and not msgspec and not orjson and not ormsgpack',
                '-p',
                'no:benchmark',
                '-p',
                'bench.pgo_fixed',
                '-q',
            ],
            env={**os.environ, 'PGO_SHARD': f'{i}/{jobs}'},
        )
        for i in range(jobs)
    ]
    codes = [p.wait() for p in procs]  # wait for all shards, no short-circuit
    # exit code 5 = empty shard (no tests collected), harmless
    sys.exit(1 if any(c not in (0, 5) for c in codes) else 0)
