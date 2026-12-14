"""PGO training run (`pgo-command` in pyproject.toml).

A script rather than an inline command: maturin runs it through `cmd /C` on Windows,
which mangles quotes. Splits bench/pgo_workload.py into a fixed number of shards and runs at most
PGO_TRAIN_JOBS of them at a time.
"""

import os
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
# Fixed, so the shard split (and the profile) does not depend on the machine's cpu count.
SHARDS = 8


def main() -> int:
    jobs = max(1, min(SHARDS, int(os.environ.get('PGO_TRAIN_JOBS') or os.cpu_count() or 1)))
    env = {**os.environ, 'PYTHONHASHSEED': '0'}
    codes = []
    running: list[subprocess.Popen] = []
    for i in range(SHARDS):
        if len(running) == jobs:
            codes.append(running.pop(0).wait())
        running.append(
            subprocess.Popen(
                [sys.executable, '-m', 'bench.pgo_workload', '--shard', f'{i}/{SHARDS}'], cwd=ROOT, env=env
            )
        )
    codes += [p.wait() for p in running]  # wait for all shards, no short-circuit
    return 1 if any(codes) else 0


if __name__ == '__main__':
    sys.exit(main())
