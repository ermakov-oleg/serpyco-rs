"""PGO training run (`pgo-command` in pyproject.toml).

A script rather than an inline command: maturin runs it through `cmd /C` on Windows,
which mangles quotes. Shards bench/pgo_workload.py over PGO_TRAIN_JOBS processes.
"""

import os
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    jobs = max(1, min(8, int(os.environ.get('PGO_TRAIN_JOBS') or os.cpu_count() or 1)))
    procs = [
        subprocess.Popen([sys.executable, '-m', 'bench.pgo_workload', '--shard', f'{i}/{jobs}'], cwd=ROOT)
        for i in range(jobs)
    ]
    codes = [p.wait() for p in procs]  # wait for all shards, no short-circuit
    return 1 if any(codes) else 0


if __name__ == '__main__':
    sys.exit(main())
