import itertools
from collections.abc import Iterable, Iterator
from typing import cast

from ._typing import CRS
from .types import (Point, MultiPoint, LineString, MultiLineString,
                    Polygon, MultiPolygon, GeometryCollection,
                    Feature, FeatureCollection, Geometry, GeoJSONValue,
                    _with_inherited_crs)

def merge(items: Iterable[GeoJSONValue]) -> GeoJSONValue:
    """ Combine a list of GeoJSON objects into the single most specific type
    that retains all information.

    For example,

    - merging two Point objects creates a MultiPoint
    - merging a Point and a LineString creates a GeometryCollection
    - merging a multiple Features creates a FeatureCollection

    Raises

    - ValueError when the list contains nothing
    - TypeError when merging a Geometry and a Feature/FeatureCollection
    """
    items = list(items)

    if len(items) == 0:
        raise ValueError("zero-length iterable cannot be merged")
    elif len(items) == 1:
        return items[0]

    t0 = type(items[0]).__name__
    if all(type(g).__name__ == t0 for g in items[1:]):
        if items[0].crs is None and any(it.crs is not None for it in items[1:]):
            raise ValueError("all inputs must share the same CRS")
        elif any(items[0].crs != it.crs for it in items[1:]):
            raise ValueError("all inputs must share the same CRS")

        if t0 == "Point":
            return MultiPoint([g.coordinates for g in cast(list[Point], items)], crs=items[0].crs)
        elif t0 == "MultiPoint":
            points = cast(list[MultiPoint], items)
            positions = itertools.chain.from_iterable(g.coordinates for g in points)
            return MultiPoint(positions, crs=items[0].crs)
        elif t0 == "LineString":
            lines = cast(list[LineString], items)
            return MultiLineString([g.coordinates for g in lines], crs=items[0].crs)
        elif t0 == "MultiLineString":
            multilines = cast(list[MultiLineString], items)
            line_parts = itertools.chain.from_iterable(g.coordinates for g in multilines)
            return MultiLineString(line_parts, crs=items[0].crs)
        elif t0 == "Polygon":
            return MultiPolygon([g.coordinates for g in cast(list[Polygon], items)], crs=items[0].crs)
        elif t0 == "MultiPolygon":
            multipolygons = cast(list[MultiPolygon], items)
            polygon_parts = itertools.chain.from_iterable(g.coordinates for g in multipolygons)
            return MultiPolygon(polygon_parts, crs=items[0].crs)
        elif t0 == "GeometryCollection":
            return GeometryCollection(cast(list[GeometryCollection], items), crs=items[0].crs)
        elif t0 == "Feature":
            return FeatureCollection(cast(list[Feature], items), crs=items[0].crs)
        elif t0 == "FeatureCollection":
            collections = cast(list[FeatureCollection], items)
            members = itertools.chain.from_iterable([f.features for f in collections])
            return FeatureCollection(list(members), crs=items[0].crs)
        else:
            raise TypeError("unhandled type '{}'".format(type(items[0]).__name__))
    elif "Feature" not in (type(g).__name__ for g in items) and \
         "FeatureCollection" not in (type(g).__name__ for g in items):
        return GeometryCollection(cast(list[Geometry], items))
    elif all(type(g).__name__ in ("Feature", "FeatureCollection") for g in items):
        features: list[Feature] = []
        for item in items:
            if type(item).__name__ == "Feature":
                features.append(cast(Feature, item))
            else:
                collection = cast(FeatureCollection, item)
                features.extend(_with_inherited_crs(feature, collection.crs)
                                for feature in collection.features)
        return FeatureCollection(features)
    else:
        raise TypeError("no rule to merge {}".format(set(type(g).__name__ for g in items)))

def burst(item: GeoJSONValue) -> Iterator[Point | LineString | Polygon | Feature]:
    """ Break a composite GeoJSON object into its atomic members.

    Members use their own CRS or inherit the nearest enclosing CRS. Existing
    members that need inherited CRS metadata are shallow-copied.
    """
    yield from _burst(item, None)


def _burst(item: GeoJSONValue, inherited_crs: CRS | None) -> Iterator[Point | LineString | Polygon | Feature]:
    crs = item.crs if item.crs is not None else inherited_crs
    geometry_type = type(item).__name__
    if geometry_type == "GeometryCollection":
        for geometry in cast(GeometryCollection, item).geometries:
            yield from _burst(geometry, crs)

    elif geometry_type == "FeatureCollection":
        for feature in cast(FeatureCollection, item).features:
            yield from _burst(feature, crs)

    elif geometry_type == "MultiPoint":
        for position in cast(MultiPoint, item).coordinates:
            yield Point(position, crs=crs)

    elif geometry_type == "MultiLineString":
        for line in cast(MultiLineString, item).coordinates:
            yield LineString(line, crs=crs)

    elif geometry_type == "MultiPolygon":
        for polygon in cast(MultiPolygon, item).coordinates:
            yield Polygon(polygon, crs=crs)

    else:
        yield _with_inherited_crs(cast(Point | LineString | Polygon | Feature, item),
                                  inherited_crs)


