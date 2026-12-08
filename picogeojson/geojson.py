from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterator, Mapping
from typing import Any, TypeVar, cast

from ._typing import CRS
from .funcs import true
from .types import (Point, MultiPoint, LineString, MultiLineString, Polygon,
                    MultiPolygon, Feature, FeatureCollection, Geometry,
                    GeometryCollection, GeoJSONValue, _with_inherited_crs)


_T = TypeVar("_T", bound=GeoJSONValue)

class GeoJSON:

    def __init__(self, raw: GeoJSONValue) -> None:
        self.raw = raw
        return

    def _geometry_getter(self, geom_type: type[_T]) -> Iterator[_T]:
        objs: deque[tuple[GeoJSONValue, CRS | None]] = deque([(self.raw, None)])
        while objs:
            obj, inherited_crs = objs.popleft()
            crs = obj.crs if obj.crs is not None else inherited_crs
            obj_type = type(obj).__name__
            if obj_type == geom_type.__name__:
                yield _with_inherited_crs(cast(_T, obj), inherited_crs)
            elif obj_type == "GeometryCollection":
                objs.extend((geometry, crs) for geometry in cast(GeometryCollection, obj).geometries)
            elif obj_type == "FeatureCollection":
                objs.extend((feature, crs) for feature in cast(FeatureCollection, obj).features)
            elif obj_type == "Feature":
                geometry = cast(Feature, obj).geometry
                if geometry is not None:
                    objs.append((geometry, crs))

    def after(self, func: Callable[[GeoJSONValue], GeoJSONValue],
              cond: Callable[[GeoJSONValue], object] = true) -> GeoJSON:
        return GeoJSON(self.raw.after(func, cond))

    def map(self, func: Callable[[_T], GeoJSONValue], typ: type[_T]) -> GeoJSON:
        return self.after(
                cast(Callable[[GeoJSONValue], GeoJSONValue], func),
                lambda obj: type(obj).__name__ == typ.__name__,
        )

    def map_features(self, func: Callable[[Feature], Feature],
                     geometry_type: type[Geometry] | None = None,
                     properties: Mapping[str, object] | None = None) -> GeoJSON:
        def matches(obj: GeoJSONValue) -> bool:
            return (type(obj).__name__ == "Feature" and
                    _feature_matches(cast(Feature, obj), geometry_type, properties))
        return self.after(cast(Callable[[GeoJSONValue], GeoJSONValue], func), matches)

    def extract(self, typ: type[_T], **kw: Any) -> Iterator[_T]:
        return self._geometry_getter(typ, **kw)

    def extract_features(self, geometry_type: type[Geometry] | None = None,
                         properties: Mapping[str, object] | None = None) -> Iterator[Feature]:
        """ Yield features that match the supplied filters.

        Parameters
        ----------
        geometry_type
            Select features by their geometry type.
        properties
            A feature must match every supplied property value.
        """
        if geometry_type is not None and not isinstance(geometry_type, type):
            raise TypeError("expected str geometry_type, got {}".format(type(geometry_type)))

        if type(self.raw).__name__ not in ("Feature", "FeatureCollection"):
            return
        for feature in self._geometry_getter(Feature):
            if _feature_matches(feature, geometry_type, properties):
                yield feature

    @property
    def points(self) -> Iterator[Point]:
        return self._geometry_getter(Point)

    @property
    def linestrings(self) -> Iterator[LineString]:
        return self._geometry_getter(LineString)

    @property
    def polygons(self) -> Iterator[Polygon]:
        return self._geometry_getter(Polygon)

    @property
    def multipoints(self) -> Iterator[MultiPoint]:
        return self._geometry_getter(MultiPoint)

    @property
    def multilinestrings(self) -> Iterator[MultiLineString]:
        return self._geometry_getter(MultiLineString)

    @property
    def multipolygons(self) -> Iterator[MultiPolygon]:
        return self._geometry_getter(MultiPolygon)

def _feature_matches(feature: Feature, geometry_type: type[Geometry] | None,
                     properties: Mapping[str, object] | None) -> bool:
    geometry = feature.geometry
    if geometry_type is not None and (geometry is None or
                                      type(geometry).__name__ != geometry_type.__name__):
        return False
    return properties is None or propmatch(feature.properties, properties)

def propmatch(testing: Mapping[str, object] | None, required: Mapping[str, object]) -> bool:
    if testing is None:
        return not required
    return all(k in testing for k in required) and \
           all(testing[k] == v for k, v in required.items())
