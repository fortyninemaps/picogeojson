from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from typing import Any, Generic, TypeAlias, TypeVar, cast

import attr

from . import validators
from ._typing import (CRS, CoordinateTransform, FeatureID, LineCoordinates,
                      PolygonCoordinates, Position, Properties)
from .orientation import is_counterclockwise
from .funcs import true

_Visited = TypeVar("_Visited")
_Result = TypeVar("_Result")
_Rings = TypeVar("_Rings", bound=list[Any])

def as_nested_lists(obj: Iterable[object]) -> list[Any]:
    """ Convert all but the lowest level of iterables to lists. """
    def is_coords(a: object) -> bool:
        return isinstance(a, Sequence) and isinstance(a[0], Sequence)
    return [as_nested_lists(cast(Sequence[object], a)) if is_coords(a) else a for a in obj]

def _position_list(positions: Iterable[Position]) -> list[Position]:
    return as_nested_lists(positions)

def _line_list(lines: Iterable[LineCoordinates]) -> list[LineCoordinates]:
    return as_nested_lists(lines)

def close_rings_inplace(obj: _Rings) -> _Rings:
    """ Ensure rings in a list of lists are closed. """
    if isinstance(obj, Iterable) and isinstance(obj[0], Iterable):
        if isinstance(cast(Sequence[Any], obj[0])[0], Iterable):
            # obj contains rings
            for part in obj:
                close_rings_inplace(part)
        else:
            # obj is a ring
            if obj[0] != obj[-1]:
                obj.append(obj[0])
    return obj

def as_closed_lists(obj: Iterable[object]) -> list[Any]:
    return close_rings_inplace(as_nested_lists(obj))

def polygon_converter(obj: Iterable[LineCoordinates]) -> list[LineCoordinates]:
    """ Ensure that rings are closed and correctly oriented. """
    rings = close_rings_inplace(as_nested_lists(obj))
    for i, ring in enumerate(rings):
        if bool(i) is is_counterclockwise(ring):
            rings[i] = ring[::-1]
    return rings

def multipolygon_converter(obj: Iterable[PolygonCoordinates]) -> list[PolygonCoordinates]:
    """ Ensure that rings closed and correctly oriented. """
    polygons = close_rings_inplace(as_nested_lists(obj))
    for j, cx in enumerate(polygons):
        for i, ring in enumerate(cx):
            if bool(i) is is_counterclockwise(ring):
                polygons[j][i] = ring[::-1]
    return polygons

class After(Generic[_Visited]):
    def after(self, func: Callable[[_Visited], _Result],
              cond: Callable[[_Visited], object] = true) -> _Visited | _Result:
        obj = cast(_Visited, self)
        return func(obj) if cond(obj) else obj

@attr.s(cmp=True, slots=True)
class Point(After["Point"]):
    coordinates: Position = attr.ib(validator=validators.depth1)
    crs: CRS | None = attr.ib(default=None)

    def transform(self, func: CoordinateTransform) -> Point:
        return Point(func(self.coordinates), self.crs)

@attr.s(cmp=True, slots=True)
class MultiPoint(After["MultiPoint"]):
    coordinates: list[Position] = attr.ib(repr=False, converter=_position_list,
                                          validator=validators.depth2)
    crs: CRS | None = attr.ib(default=None, repr=False)

    def transform(self, func: CoordinateTransform) -> MultiPoint:
        return MultiPoint(list(map(func, self.coordinates)), self.crs)

@attr.s(cmp=True, slots=True)
class LineString(After["LineString"]):
    coordinates: list[Position] = attr.ib(repr=False, converter=_position_list,
                                          validator=validators.depth2)
    crs: CRS | None = attr.ib(default=None, repr=False)

    def transform(self, func: CoordinateTransform) -> LineString:
        return LineString(list(map(func, self.coordinates)), self.crs)

@attr.s(cmp=True, slots=True)
class MultiLineString(After["MultiLineString"]):
    coordinates: list[LineCoordinates] = attr.ib(repr=False, converter=_line_list,
                                                  validator=validators.depth3)
    crs: CRS | None = attr.ib(default=None, repr=False)

    def transform(self, func: CoordinateTransform) -> MultiLineString:
        return MultiLineString([list(map(func, cx)) for cx in self.coordinates],
                               self.crs)

@attr.s(cmp=True, slots=True)
class Polygon(After["Polygon"]):
    coordinates: list[LineCoordinates] = attr.ib(repr=False, converter=polygon_converter,
                                                  validator=validators.depth3)
    crs: CRS | None = attr.ib(default=None, repr=False)

    def transform(self, func: CoordinateTransform) -> Polygon:
        return Polygon([list(map(func, cx)) for cx in self.coordinates], self.crs)

@attr.s(cmp=True, slots=True)
class MultiPolygon(After["MultiPolygon"]):
    coordinates: list[PolygonCoordinates] = attr.ib(repr=False, converter=multipolygon_converter,
                                                     validator=validators.depth4)
    crs: CRS | None = attr.ib(default=None, repr=False)

    def transform(self, func: CoordinateTransform) -> MultiPolygon:
        return MultiPolygon([[list(map(func, cx)) for cx in poly] for poly in self.coordinates],
                            self.crs)

@attr.s(cmp=True, slots=True)
class GeometryCollection(After["Geometry"]):
    geometries: Sequence[Geometry] = attr.ib(validator=validators.only_geometries)
    crs: CRS | None = attr.ib(default=None, repr=False)

    def __add__(self, other: GeometryCollection) -> GeometryCollection:
        geometries = cast(list[Geometry], self.geometries) + cast(list[Geometry], other.geometries)
        return GeometryCollection(geometries, self.crs)

    def after(self, func: Callable[[Geometry], _Result],
              cond: Callable[[Geometry], object] = true) -> GeometryCollection | _Result:
        geometries = cast("list[Geometry]", [g.after(func, cond=cond) for g in self.geometries])
        geom = GeometryCollection(geometries, crs=self.crs)
        return func(geom) if cond(self) else geom

    def transform(self, func: CoordinateTransform) -> GeometryCollection:
        return GeometryCollection([g.transform(func) for g in self.geometries],
                                  crs=self.crs)

    def map(self, func: Callable[[Geometry], Geometry]) -> GeometryCollection:
        """ Apply *func* to each member. """
        return GeometryCollection(list(map(func, self.geometries)), crs=self.crs)

    def flatmap(self, func: Callable[[Geometry], GeometryCollection]) -> GeometryCollection:
        """ Apply *func* to each member and concatenate the resulting geometries. """
        geometries = [geometry for geom in self.geometries
                               for geometry in func(geom).geometries]
        return GeometryCollection(geometries, crs=self.crs)


CoordinateGeometry: TypeAlias = Point | MultiPoint | LineString | MultiLineString | Polygon | MultiPolygon
Geometry: TypeAlias = CoordinateGeometry | GeometryCollection
# Older attrs versions snapshot globals before the recursive alias exists.
GeometryCollection.__init__.__annotations__["geometries"] = Sequence[Geometry]


@attr.s(cmp=True, slots=True)
class Feature(After["Geometry | Feature"]):
    geometry: Geometry = attr.ib(validator=validators.is_geometry)
    properties: Properties = attr.ib()
    id: FeatureID = attr.ib(default=None, repr=False)
    crs: CRS | None = attr.ib(default=None, repr=False)

    def after(self, func: Callable[[Geometry | Feature], _Result],
              cond: Callable[[Geometry | Feature], object] = true) -> Feature | _Result:
        geometry = cast("Geometry", self.geometry.after(func, cond=cond))
        f = Feature(geometry, self.properties, id=self.id, crs=self.crs)
        return func(f) if cond(self) else f

    def transform(self, func: CoordinateTransform) -> Feature:
        return Feature(self.geometry.transform(func), self.properties, self.id,
                       self.crs)

    def map_geometry(self, func: Callable[[Geometry], Geometry]) -> Feature:
        """ Return a new feature with *func* applied to its geometry. """
        return Feature(func(self.geometry), self.properties, self.id, self.crs)

    def map_properties(self, func: Callable[[Properties], Properties]) -> Feature:
        """ Return a new feature with *func* applied to its properties. """
        return Feature(self.geometry, func(self.properties), self.id, self.crs)

@attr.s(cmp=True, slots=True)
class FeatureCollection(After["GeoJSONValue"]):
    features: Sequence[Feature] = attr.ib(validator=validators.only_features)
    crs: CRS | None = attr.ib(default=None, repr=False)

    def __add__(self, other: FeatureCollection) -> FeatureCollection:
        features = cast(list[Feature], self.features) + cast(list[Feature], other.features)
        return FeatureCollection(features, self.crs)

    def after(self, func: Callable[[GeoJSONValue], _Result],
              cond: Callable[[GeoJSONValue], object] = true) -> FeatureCollection | _Result:
        features = cast(list[Feature], [f.after(func, cond=cond) for f in self.features])
        fc = FeatureCollection(features, crs=self.crs)
        return func(fc) if cond(self) else fc

    def transform(self, func: CoordinateTransform) -> FeatureCollection:
        return FeatureCollection([f.transform(func) for f in self.features],
                                  crs=self.crs)

    def map(self, func: Callable[[Feature], Feature]) -> FeatureCollection:
        """ Apply *func* to each member. """
        return FeatureCollection(list(map(func, self.features)))

    def flatmap(self, func: Callable[[Feature], FeatureCollection]) -> FeatureCollection:
        """ Apply *func* to each member and concatenate the resulting features. """
        features = [feature for feat in self.features
                            for feature in func(feat).features]
        return FeatureCollection(features)


GeoJSONValue: TypeAlias = Geometry | Feature | FeatureCollection
