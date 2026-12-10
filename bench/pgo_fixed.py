"""Pytest plugin for PGO training: a `benchmark` fixture with a fixed call count.

Replaces pytest-benchmark (`-p no:benchmark -p bench.pgo_fixed`) so every build
runs the same number of iterations and yields a reproducible profile.
`PGO_SHARD=i/n` keeps every n-th collected test, to split training across processes.
"""

import os

import pytest


ITERATIONS = int(os.environ.get('PGO_TRAIN_ITERATIONS', '40'))


class FixedBenchmark:
    def __init__(self):
        self.extra_info = {}
        self.group = None

    def __call__(self, target, *args, **kwargs):
        result = None
        for _ in range(ITERATIONS):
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
def benchmark():
    return FixedBenchmark()


# trylast: slice the list left after `-k` deselection, not before it.
@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(items):
    shard = os.environ.get('PGO_SHARD')
    if shard:
        index, count = map(int, shard.split('/'))
        items[:] = items[index::count]
