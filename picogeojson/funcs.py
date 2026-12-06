from typing import TypeVar


_T = TypeVar("_T")


def identity(a: _T) -> _T:
    return a

def true(a: object) -> bool:
    return True
