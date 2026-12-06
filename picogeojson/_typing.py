from collections.abc import Callable, Mapping, Sequence
from os import PathLike
from typing import Any, ContextManager, Protocol, TypeAlias


Position: TypeAlias = Sequence[float]
LineCoordinates: TypeAlias = Sequence[Position]
PolygonCoordinates: TypeAlias = Sequence[LineCoordinates]
MultiPolygonCoordinates: TypeAlias = Sequence[PolygonCoordinates]
Coordinates: TypeAlias = Position | LineCoordinates | PolygonCoordinates | MultiPolygonCoordinates
CoordinateTransform: TypeAlias = Callable[[Position], Position]

# Properties and foreign members can contain arbitrary JSON values.
CRS: TypeAlias = Mapping[str, object]
Properties: TypeAlias = dict[str, Any] | None
FeatureID: TypeAlias = str | float | None
FilePath: TypeAlias = str | bytes | PathLike[str] | PathLike[bytes] | int


class Readable(Protocol):
    def read(self) -> str | bytes: ...


class Writable(Protocol):
    def write(self, data: str, /) -> object: ...


class ReadablePath(Protocol):
    def open(self) -> ContextManager[Readable]: ...


class WritablePath(Protocol):
    def open(self, mode: str, /) -> ContextManager[Writable]: ...
