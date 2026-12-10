from typing import Annotated, Any, Callable

import pytest
from serpyco_rs import Serializer, metadata


def repeat(func: Callable[[], Any], count: int = 1000) -> Callable[[], Any]:
    def inner():
        for _i in range(count):
            func()

    return inner


def _dict_length_supported() -> bool:
    # Behaviour-only feature (no new public name): older versions silently ignore MinLength on a dict.
    try:
        Serializer(Annotated[dict[str, int], metadata.MinLength(1)]).load({})
    except Exception:
        return True
    return False


# Features the benches use that older releases lack; the installed serpyco_rs is probed, not its version.
_FEATURES = {
    'Pattern': lambda: hasattr(metadata, 'Pattern'),
    'post_load': lambda: hasattr(metadata, 'post_load'),
    'dict MinLength/MaxLength': _dict_length_supported,
}
_AVAILABLE = {name: probe() for name, probe in _FEATURES.items()}


def requires(feature: str) -> pytest.MarkDecorator:
    """Skip a bench when the installed serpyco_rs lacks ``feature``. Unknown name raises KeyError at import."""
    return pytest.mark.skipif(not _AVAILABLE[feature], reason=f'serpyco_rs lacks {feature}')
