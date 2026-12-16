import pytest


def lib_params(libs):
    """Contenders that run no serpyco_rs code get the `competitor` mark."""
    return [pytest.param(lib, marks=() if lib.startswith('serpyco_rs') else pytest.mark.competitor) for lib in libs]
