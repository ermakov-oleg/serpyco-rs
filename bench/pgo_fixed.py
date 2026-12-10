"""Pytest plugin for PGO training: a `benchmark` fixture with a fixed call count.

Replaces pytest-benchmark (`-p no:benchmark -p bench.pgo_fixed`) so every build
runs the same number of iterations and yields a reproducible profile.
Equal counts underweight cheap benches relative to the old time-based training
(profile hot paths of per-item types went cold), so MULTIPLIERS scales them up.
`PGO_SHARD=i/n` keeps every n-th collected test, to split training across processes.
"""

import os
from fnmatch import fnmatchcase

import pytest


ITERATIONS = int(os.environ.get('PGO_TRAIN_ITERATIONS', '10'))

# First matching node-id pattern wins. Multipliers approximate how many more calls a
# bench of that group fits into the old 0.3 s time budget than a heavy list bench.
MULTIPLIERS = [
    ('*test_github_issue*', 4000),
    ('*small_list*', 100),
    ('*::test_*_list_*', 1),
    ('*dict_simple_types*', 1),
    ('*dict_constrained*', 1),
    ('*test_full.py*', 1),
    ('*uuid*', 20),
    ('*test_flatten.py*', 60),
    ('*', 100),
]


def iterations_for(nodeid):
    return ITERATIONS * next(m for pattern, m in MULTIPLIERS if fnmatchcase(nodeid, pattern))


class FixedBenchmark:
    def __init__(self, iterations):
        self.extra_info = {}
        self.group = None
        self.iterations = iterations

    def __call__(self, target, *args, **kwargs):
        result = None
        for _ in range(self.iterations):
            result = target(*args, **kwargs)
        return result

    def pedantic(self, target, args=(), kwargs=None, *, setup=None, rounds=1, iterations=1, warmup_rounds=0):
        kwargs = kwargs or {}
        result = None
        for _ in range(rounds):
            if setup is not None:
                setup_result = setup()
                if setup_result is not None:
                    args, kwargs = setup_result
            for _ in range(iterations):
                result = target(*args, **kwargs)
        return result


@pytest.fixture
def benchmark(request):
    return FixedBenchmark(iterations_for(request.node.nodeid))


# trylast: slice the list left after `-k` deselection, not before it.
@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(items):
    shard = os.environ.get('PGO_SHARD')
    if shard:
        index, count = map(int, shard.split('/'))
        items[:] = items[index::count]
