import os
import sys

import pytest
from hypothesis import HealthCheck, settings
from serpyco_rs._describe import _NAME_CACHE, _generate_unique_name


# Derandomized, so a failure (or a crash, which leaves no shrunk example) reproduces on rerun and
# never blocks an unrelated PR. `HYPOTHESIS_PROFILE=thorough` searches far wider with a random seed.
_PROPERTY_SETTINGS = {'deadline': None, 'suppress_health_check': [HealthCheck.too_slow, HealthCheck.data_too_large]}
settings.register_profile('ci', max_examples=30, derandomize=True, database=None, **_PROPERTY_SETTINGS)
settings.register_profile('thorough', max_examples=5000, print_blob=True, **_PROPERTY_SETTINGS)
settings.load_profile(os.environ.get('HYPOTHESIS_PROFILE', 'ci'))

collect_ignore_glob = []

if sys.version_info[:2] < (3, 11):
    collect_ignore_glob += ['*_py311.py']

if sys.version_info[:2] < (3, 12):
    collect_ignore_glob += ['*_py312.py']


@pytest.fixture(autouse=True)
def _clear_name_cache():
    # Clear the name cache before each test to avoid side effects between tests
    _NAME_CACHE.clear()
    _generate_unique_name.cache_clear()
