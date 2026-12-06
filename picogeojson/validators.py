from collections.abc import Iterable
from numbers import Number
from typing import Any

from ._typing import LineCoordinates, MultiPolygonCoordinates, PolygonCoordinates, Position

# Point
def depth1(cls: object, attr: object, val: Position) -> None:
    if not hasattr(val, "__getitem__") or not isinstance(val[0], Number):
        raise TypeError("received {} but require position iterable".format(val))

# LineString
def depth2(cls: object, attr: object, val: LineCoordinates) -> None:
    depth1(cls, attr, val[0])
    if not hasattr(val[0], "__getitem__"):
        raise TypeError("received {} but require list of positions".format(val))

# Polygon, MultiLineString
def depth3(cls: object, attr: object, val: PolygonCoordinates) -> None:
    depth2(cls, attr, val[0])
    if not hasattr(val[0][0], "__getitem__"):
        raise TypeError("received {} but require list of position lists".format(val))

# MultiPolygon
def depth4(cls: object, attr: object, val: MultiPolygonCoordinates) -> None:
    depth3(cls, attr, val[0])
    if not hasattr(val[0][0][0], "__getitem__"):
        raise TypeError("received {} but require list of position ring lists".format(val))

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


