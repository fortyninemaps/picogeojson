from collections.abc import Iterable, Mapping, Sequence
from decimal import Decimal
from math import isfinite
from numbers import Rational, Real
from typing import Any, TypeAlias, cast

from ._typing import LineCoordinates, MultiPolygonCoordinates, PolygonCoordinates, Position

_CoordinateLevel: TypeAlias = tuple[str, str, int]
_POSITION = ("Position", "ordinates", 2)
_ARRAY = ("Coordinate array", "members", 1)
_RING = ("Linear ring", "positions", 3)
_POLYGON = ("Polygon", "rings", 1)

_COORDINATE_LEVELS: dict[str, tuple[_CoordinateLevel, ...]] = {
    "Point": (_POSITION,),
    "MultiPoint": (("MultiPoint", "positions", 1), _POSITION),
    "LineString": (("LineString", "positions", 2), _POSITION),
    "MultiLineString": (("MultiLineString", "lines", 1), ("LineString", "positions", 2), _POSITION),
    "Polygon": (_POLYGON, _RING, _POSITION),
    "MultiPolygon": (("MultiPolygon", "polygons", 1), _POLYGON, _RING, _POSITION),
}


def _validate_ordinate(value: object) -> None:
    if isinstance(value, bool) or not isinstance(value, (Real, Decimal)):
        raise TypeError("coordinate ordinates must be real numbers")
    if not isinstance(value, Rational):
        if (isinstance(value, Decimal) and not value.is_finite()) or not isfinite(value):
            raise ValueError("coordinate ordinates must be finite")


def _validate_shape(value: object, levels: tuple[_CoordinateLevel, ...]) -> None:
    name, members, minimum = levels[0]
    value_type = type(value)
    if (value_type is not list and value_type is not tuple
            and (isinstance(value, (str, bytes, bytearray, Mapping))
                 or not hasattr(value, "__len__") or not hasattr(value, "__getitem__"))):
        raise TypeError(f"{name} must be a coordinate array")
    coordinates = cast(Sequence[object], value)
    if len(levels) == 1:
        for ordinate in coordinates:
            if type(ordinate) is float:
                if not isfinite(ordinate):
                    raise ValueError("coordinate ordinates must be finite")
            elif type(ordinate) is not int:
                _validate_ordinate(ordinate)
    else:
        child_levels = levels[1:]
        for child in coordinates:
            _validate_shape(child, child_levels)
    if len(coordinates) < minimum:
        raise ValueError(f"{name} must contain at least {minimum} {members}")


def validate_coordinates(geometry_type: str, value: object, *, allow_open_rings: bool = False) -> None:
    levels = _COORDINATE_LEVELS.get(geometry_type)
    if levels is None:
        raise TypeError(f"unknown coordinate geometry type {geometry_type!r}")
    _validate_shape(value, levels)

    if geometry_type in ("Polygon", "MultiPolygon"):
        polygons = (cast(MultiPolygonCoordinates, value) if geometry_type == "MultiPolygon"
                    else (cast(PolygonCoordinates, value),))
        for polygon in polygons:
            for ring in polygon:
                # Compare positions by value when their sequence types differ.
                closed = tuple(ring[0]) == tuple(ring[-1])
                if (closed or not allow_open_rings) and len(ring) < 4:
                    raise ValueError("a closed linear ring must contain at least 4 positions")
                if not closed and not allow_open_rings:
                    raise ValueError("a linear ring must be closed")


def depth1(cls: object, attr: object, val: Position) -> None:
    _validate_shape(val, (_POSITION,))

def depth2(cls: object, attr: object, val: LineCoordinates) -> None:
    _validate_shape(val, (_ARRAY, _POSITION))

def depth3(cls: object, attr: object, val: PolygonCoordinates) -> None:
    _validate_shape(val, (_ARRAY, _ARRAY, _POSITION))

def depth4(cls: object, attr: object, val: MultiPolygonCoordinates) -> None:
    _validate_shape(val, (_ARRAY, _ARRAY, _ARRAY, _POSITION))

# GeometryCollection

GEOMETRY_TYPE_NAMES = {"Point", "LineString", "Polygon",
                       "MultiPoint", "MultiLineString", "MultiPolygon",
                       "GeometryCollection"}
def only_geometries(cls: object, attr: object, val: Iterable[object]) -> None:
    if any(type(g).__name__ not in GEOMETRY_TYPE_NAMES for g in val):
        raise TypeError("all members of a GeometryCollection must be geometries")

def is_geometry(cls: object, attr: object, val: Any) -> None:
    if type(val).__name__ not in GEOMETRY_TYPE_NAMES:
        raise TypeError("value must be a geometry")

# FeatureCollection
def only_features(cls: object, attr: object, val: Iterable[object]) -> None:
    if any(type(f).__name__ != "Feature" for f in val):
        raise TypeError("all members of a FeatureCollection must be features")


