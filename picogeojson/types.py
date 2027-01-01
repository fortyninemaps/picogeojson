from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from copy import copy
from dataclasses import dataclass, field, fields, is_dataclass
from reprlib import recursive_repr
from typing import Any, Generic, NamedTuple, TypeAlias, TypeVar, cast

from . import validators
from ._typing import (CRS, CoordinateTransform, FeatureID, LineCoordinates,
                      PolygonCoordinates, Position, Properties)
from .crs import _supports_antimeridian_cutting
from .orientation import is_counterclockwise, planar_polygon_rings
from .funcs import true
from .longitude import longitude_coverage

_Visited = TypeVar("_Visited")
_Result = TypeVar("_Result")
_Rings = TypeVar("_Rings", bound=list[Any])

def as_nested_lists(obj: Iterable[object]) -> list[Any]:
    """ Convert all but the lowest level of iterables to lists. """
    def is_coords(a: object) -> bool:
        return (isinstance(a, Sequence) and not isinstance(a, (str, bytes, bytearray))
                and len(a) > 0 and isinstance(a[0], Sequence))
    return [as_nested_lists(cast(Sequence[object], a)) if is_coords(a) else a for a in obj]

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

def _close_and_orient_ring(ring: list[Position], clockwise: bool, geographic: bool) -> LineCoordinates:
    if tuple(ring[0]) != tuple(ring[-1]):
        ring.append(ring[0])
    if clockwise is not is_counterclockwise(ring):
        return ring
    # Reversing a pole-winding ring would switch its enclosed pole.
    if geographic and longitude_coverage(ring).winding in (-1, 1):
        return ring
    return ring[::-1]

def _prepare_polygon_rings(rings: list[list[Position]], geographic: bool) -> list[LineCoordinates]:
    return [_close_and_orient_ring(ring, bool(i), geographic) for i, ring in enumerate(rings)]

def polygon_converter(obj: Iterable[LineCoordinates], crs: CRS | None = None) -> list[LineCoordinates]:
    """ Ensure that rings are closed and correctly oriented. """
    rings = [list(ring) for ring in obj]
    validators.validate_coordinates("Polygon", rings, allow_open_rings=True)
    return _prepare_polygon_rings(rings, _supports_antimeridian_cutting(crs))

def multipolygon_converter(obj: Iterable[PolygonCoordinates],
                           crs: CRS | None = None) -> list[PolygonCoordinates]:
    """ Ensure that rings are closed and correctly oriented. """
    polygons = [[list(ring) for ring in polygon] for polygon in obj]
    validators.validate_coordinates("MultiPolygon", polygons, allow_open_rings=True)
    geographic = _supports_antimeridian_cutting(crs)
    return [_prepare_polygon_rings(polygon, geographic) for polygon in polygons]


class SuppliedBounds(NamedTuple):
    """Keep the author's box and the original axis limits, independent of mutable coordinates."""

    values: tuple[float, ...]
    limits: tuple[float, ...]
    geographic: bool

    def covers_longitudes(self, boxes: list[list[float]]) -> bool:
        n = len(self.values) // 2
        west, east = self.values[0], self.values[n]
        if west <= east:
            return west <= self.limits[0] and east >= self.limits[n]
        # A single connected path must fit entirely on one side of the gap.
        return (self.geographic and -180 <= self.limits[0] and self.limits[n] <= 180
                and all(b[0] >= west or b[len(b)//2] <= east for b in boxes))


class After(Generic[_Visited]):
    # Optional read metadata does not participate in construction or comparison.
    _supplied_bounds: SuppliedBounds | None = None

    @recursive_repr()
    def __repr__(self) -> str:
        if not is_dataclass(self):
            return object.__repr__(self)
        name = type(self).__qualname__.rsplit("<locals>.", 1)[-1]
        visible = ", ".join(f"{member.name}={getattr(self, member.name)!r}"
                            for member in fields(self) if member.repr)
        return f"{name}({visible})"

    def __getstate__(self) -> tuple[object, ...] | dict[str, object]:
        if not is_dataclass(self):
            return vars(self)
        if self._supplied_bounds is not None:
            state = {member.name: getattr(self, member.name) for member in fields(self)}
            state["_supplied_bounds"] = self._supplied_bounds
            return state
        # A positional state can also be loaded by older releases.
        return tuple(getattr(self, member.name) for member in fields(self))

    def __setstate__(self, state: tuple[object, ...] | dict[str, object]) -> None:
        if not is_dataclass(self):
            vars(self).update(cast(dict[str, object], state))
            return
        members = fields(self)
        if isinstance(state, tuple):
            state = {member.name: value for member, value in zip(members, state)}
        elif "_supplied_bounds" in state:
            self._supplied_bounds = cast(SuppliedBounds, state["_supplied_bounds"])
        for member in members:
            if member.name in state:
                object.__setattr__(self, member.name, state[member.name])

    def after(self, func: Callable[[_Visited], _Result],
              cond: Callable[[_Visited], object] = true) -> _Visited | _Result:
        obj = cast(_Visited, self)
        return func(obj) if cond(obj) else obj

@dataclass(order=True, repr=False, slots=True)
class Point(After["Point"]):
    coordinates: Position
    crs: CRS | None = None

    def __post_init__(self) -> None:
        validators.validate_coordinates("Point", self.coordinates)

    def transform(self, func: CoordinateTransform) -> Point:
        return Point(func(self.coordinates), self.crs)

@dataclass(order=True, repr=False, slots=True)
class MultiPoint(After["MultiPoint"]):
    coordinates: list[Position] = field(repr=False)
    crs: CRS | None = field(default=None, repr=False)

    def __init__(self, coordinates: Iterable[Position], crs: CRS | None = None) -> None:
        self.coordinates = as_nested_lists(coordinates)
        self.crs = crs
        validators.validate_coordinates("MultiPoint", self.coordinates)

    def transform(self, func: CoordinateTransform) -> MultiPoint:
        return MultiPoint(list(map(func, self.coordinates)), self.crs)

@dataclass(order=True, repr=False, slots=True)
class LineString(After["LineString"]):
    coordinates: list[Position] = field(repr=False)
    crs: CRS | None = field(default=None, repr=False)

    def __init__(self, coordinates: Iterable[Position], crs: CRS | None = None) -> None:
        self.coordinates = as_nested_lists(coordinates)
        self.crs = crs
        validators.validate_coordinates("LineString", self.coordinates)

    def transform(self, func: CoordinateTransform) -> LineString:
        return LineString(list(map(func, self.coordinates)), self.crs)

@dataclass(order=True, repr=False, slots=True)
class MultiLineString(After["MultiLineString"]):
    coordinates: list[LineCoordinates] = field(repr=False)
    crs: CRS | None = field(default=None, repr=False)

    def __init__(self, coordinates: Iterable[LineCoordinates], crs: CRS | None = None) -> None:
        self.coordinates = as_nested_lists(coordinates)
        self.crs = crs
        validators.validate_coordinates("MultiLineString", self.coordinates)

    def transform(self, func: CoordinateTransform) -> MultiLineString:
        return MultiLineString([list(map(func, cx)) for cx in self.coordinates],
                               self.crs)

@dataclass(order=True, repr=False, slots=True)
class Polygon(After["Polygon"]):
    coordinates: list[LineCoordinates] = field(repr=False)
    crs: CRS | None = field(default=None, repr=False)

    def __init__(self, coordinates: Iterable[LineCoordinates], crs: CRS | None = None) -> None:
        self.coordinates = polygon_converter(coordinates, crs)
        self.crs = crs

    @classmethod
    def _from_decoded(cls, coordinates: list[list[Position]], crs: CRS | None) -> Polygon:
        """Validate and normalize coordinate arrays owned by the JSON decoder."""
        validators.validate_coordinates("Polygon", coordinates, allow_open_rings=True)
        polygon = cls.__new__(cls)
        polygon.coordinates = _prepare_polygon_rings(coordinates, _supports_antimeridian_cutting(crs))
        polygon.crs = crs
        return polygon

    def transform(self, func: CoordinateTransform) -> Polygon:
        return Polygon([list(map(func, cx)) for cx in self.coordinates], self.crs)

@dataclass(order=True, repr=False, slots=True)
class MultiPolygon(After["MultiPolygon"]):
    coordinates: list[PolygonCoordinates] = field(repr=False)
    crs: CRS | None = field(default=None, repr=False)

    def __init__(self, coordinates: Iterable[PolygonCoordinates], crs: CRS | None = None) -> None:
        self.coordinates = multipolygon_converter(coordinates, crs)
        self.crs = crs

    @classmethod
    def _from_decoded(cls, coordinates: list[list[list[Position]]],
                      crs: CRS | None) -> MultiPolygon:
        """Validate and normalize coordinate arrays owned by the JSON decoder."""
        validators.validate_coordinates("MultiPolygon", coordinates, allow_open_rings=True)
        multipolygon = cls.__new__(cls)
        geographic = _supports_antimeridian_cutting(crs)
        multipolygon.coordinates = [_prepare_polygon_rings(polygon, geographic)
                                    for polygon in coordinates]
        multipolygon.crs = crs
        return multipolygon

    def transform(self, func: CoordinateTransform) -> MultiPolygon:
        return MultiPolygon([[list(map(func, cx)) for cx in poly] for poly in self.coordinates],
                            self.crs)

@dataclass(order=True, repr=False, slots=True)
class GeometryCollection(After["Geometry"]):
    geometries: Sequence[Geometry]
    crs: CRS | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        validators.only_geometries(self, None, self.geometries)

    def __add__(self, other: GeometryCollection) -> GeometryCollection:
        geometries = cast(list[Geometry], self.geometries) + cast(list[Geometry], other.geometries)
        return GeometryCollection(geometries, self.crs)

    def after(self, func: Callable[[Geometry], _Result],
              cond: Callable[[Geometry], object] = true) -> GeometryCollection | _Result:
        geometries = cast("list[Geometry]", [g.after(func, cond=cond) for g in self.geometries])
        geom = _retain_bounds(GeometryCollection(geometries, crs=self.crs), self)
        return func(geom) if cond(self) else geom

    def transform(self, func: CoordinateTransform) -> GeometryCollection:
        return GeometryCollection([g.transform(func) for g in self.geometries],
                                  crs=self.crs)

    def map(self, func: Callable[[Geometry], Geometry]) -> GeometryCollection:
        """ Apply *func* to each member. """
        return _retain_bounds(GeometryCollection(list(map(func, self.geometries)), crs=self.crs), self)

    def flatmap(self, func: Callable[[Geometry], GeometryCollection]) -> GeometryCollection:
        """ Apply *func* to each member and concatenate the resulting geometries. """
        geometries: list[Geometry] = []
        for geom in self.geometries:
            mapped = func(geom)
            inherited = mapped.crs if mapped.crs != self.crs else None
            geometries.extend(_with_inherited_crs(g, inherited) for g in mapped.geometries)
        return GeometryCollection(geometries, crs=self.crs)


CoordinateGeometry: TypeAlias = Point | MultiPoint | LineString | MultiLineString | Polygon | MultiPolygon
Geometry: TypeAlias = CoordinateGeometry | GeometryCollection


@dataclass(order=True, repr=False, slots=True)
class Feature(After["Geometry | Feature"]):
    geometry: Geometry | None
    properties: Properties
    id: FeatureID = field(default=None, repr=False)
    crs: CRS | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if self.geometry is not None:
            validators.is_geometry(self, None, self.geometry)

    def after(self, func: Callable[[Geometry | Feature], _Result],
              cond: Callable[[Geometry | Feature], object] = true) -> Feature | _Result:
        geometry = self.geometry
        if geometry is not None:
            geometry = cast("Geometry | None", geometry.after(func, cond=cond))
        f = _retain_bounds(Feature(geometry, self.properties, id=self.id, crs=self.crs), self)
        return func(f) if cond(self) else f

    def transform(self, func: CoordinateTransform) -> Feature:
        geometry = self.geometry
        return Feature(geometry.transform(func) if geometry is not None else None,
                       self.properties, self.id, self.crs)

    def map_geometry(self, func: Callable[[Geometry], Geometry | None]) -> Feature:
        """ Return a new feature, applying *func* if it has a geometry. """
        geometry = self.geometry
        mapped = func(geometry) if geometry is not None else None
        return _retain_bounds(Feature(mapped, self.properties, self.id, self.crs), self)

    def map_properties(self, func: Callable[[Properties], Properties]) -> Feature:
        """ Return a new feature with *func* applied to its properties. """
        return _retain_bounds(Feature(self.geometry, func(self.properties), self.id, self.crs), self)

@dataclass(order=True, repr=False, slots=True)
class FeatureCollection(After["GeoJSONValue"]):
    features: Sequence[Feature]
    crs: CRS | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        validators.only_features(self, None, self.features)

    def __add__(self, other: FeatureCollection) -> FeatureCollection:
        features = cast(list[Feature], self.features) + cast(list[Feature], other.features)
        return FeatureCollection(features, self.crs)

    def after(self, func: Callable[[GeoJSONValue], _Result],
              cond: Callable[[GeoJSONValue], object] = true) -> FeatureCollection | _Result:
        features = cast(list[Feature], [f.after(func, cond=cond) for f in self.features])
        fc = _retain_bounds(FeatureCollection(features, crs=self.crs), self)
        return func(fc) if cond(self) else fc

    def transform(self, func: CoordinateTransform) -> FeatureCollection:
        return FeatureCollection([f.transform(func) for f in self.features],
                                  crs=self.crs)

    def map(self, func: Callable[[Feature], Feature]) -> FeatureCollection:
        """ Apply *func* to each member. """
        return _retain_bounds(FeatureCollection(list(map(func, self.features)), crs=self.crs), self)

    def flatmap(self, func: Callable[[Feature], FeatureCollection]) -> FeatureCollection:
        """ Apply *func* to each member and concatenate the resulting features. """
        features: list[Feature] = []
        for feat in self.features:
            mapped = func(feat)
            inherited = mapped.crs if mapped.crs != self.crs else None
            features.extend(_with_inherited_crs(f, inherited) for f in mapped.features)
        return FeatureCollection(features, crs=self.crs)


GeoJSONValue: TypeAlias = Geometry | Feature | FeatureCollection
_GeoJSON = TypeVar("_GeoJSON", bound=GeoJSONValue)


def _retain_bounds(obj: _GeoJSON, source: _GeoJSON) -> _GeoJSON:
    """Share immutable input bounds across maps. The writer checks the new geometry."""
    if source._supplied_bounds is not None:
        obj._supplied_bounds = source._supplied_bounds
    return obj


def _with_inherited_crs(obj: _GeoJSON, inherited_crs: CRS | None) -> _GeoJSON:
    if obj.crs is None and inherited_crs is not None:
        obj = copy(obj)
        obj.crs = inherited_crs
        if isinstance(obj, (Polygon, MultiPolygon)) and not _supports_antimeridian_cutting(inherited_crs):
            if isinstance(obj, Polygon):
                obj.coordinates = planar_polygon_rings(obj.coordinates)
            else:
                obj.coordinates = [planar_polygon_rings(polygon) for polygon in obj.coordinates]
    return obj
