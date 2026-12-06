from collections.abc import Callable
from typing import TypeVar


_T = TypeVar("_T", bound=Callable[..., object])


def docstring_insert(*s: object) -> Callable[[_T], _T]:
    def wrapped(obj: _T) -> _T:
        try:
            if obj.__doc__ is not None:
                obj.__doc__ = obj.__doc__.format(*s)
        except (AttributeError, TypeError):
            # Some objects have a read-only docstring.
            pass
        return obj
    return wrapped

