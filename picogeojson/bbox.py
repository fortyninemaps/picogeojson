from collections.abc import Iterable, Iterator, Mapping, Sequence
from itertools import chain, zip_longest
from typing import Any, cast

from ._typing import (Coordinates, LineCoordinates, MultiPolygonCoordinates,
                      PolygonCoordinates, Position)
from .types import CoordinateGeometry, Feature, FeatureCollection, Geometry, GeometryCollection

def _coordinate_bbox(geometry_type: str, coordinates: Coordinates) -> list[float] | None:
    positions: Iterable[Position]
    if geometry_type == "Point":
        positions = (cast(Position, coordinates),)
    elif geometry_type in ("LineString", "MultiPoint"):
        positions = cast(LineCoordinates, coordinates)
    elif geometry_type in ("Polygon", "MultiLineString"):
        positions = chain.from_iterable(cast(PolygonCoordinates, coordinates))
    elif geometry_type == "MultiPolygon":
        positions = chain.from_iterable(chain.from_iterable(cast(MultiPolygonCoordinates, coordinates)))
    else:
        raise TypeError("type '{}' is not a geometry with a bbox".format(geometry_type))
    return coordstring_bbox(positions)

def geom_bbox(geom: Geometry) -> list[float] | None:
    geometry_type = type(geom).__name__
    if geometry_type == "GeometryCollection":
        return geometry_collection_bbox(cast(GeometryCollection, geom))
    if not hasattr(geom, "coordinates"):
        raise TypeError("type '{}' is not a geometry with a bbox".format(geometry_type))
    return _coordinate_bbox(geometry_type, cast(CoordinateGeometry, geom).coordinates)

def feature_bbox(feature: Feature) -> list[float] | None:
    geometry = feature.geometry
    return geom_bbox(geometry) if geometry is not None else None

def geometry_collection_bbox(coll: GeometryCollection) -> list[float] | None:
    return _combine_bboxes(map(geom_bbox, coll.geometries))

def feature_collection_bbox(coll: FeatureCollection) -> list[float] | None:
    return _combine_bboxes(map(feature_bbox, coll.features))

def geojson_bbox(data: Mapping[str, Any]) -> list[float] | None:
    """ Return the bounds of the coordinates in a serialised GeoJSON object. """
    geometry_type = data["type"]
    if geometry_type == "Feature":
        geometry = data["geometry"]
        return geojson_bbox(geometry) if geometry is not None else None
    if geometry_type == "FeatureCollection":
        return _combine_bboxes(map(geojson_bbox, data["features"]))
    if geometry_type == "GeometryCollection":
        return _combine_bboxes(map(geojson_bbox, data["geometries"]))
    return _coordinate_bbox(geometry_type, data["coordinates"])

def _combine_bboxes(boxes: Iterable[list[float] | None]) -> list[float] | None:
    def corners() -> Iterator[Position]:
        for box in boxes:
            if box is not None:
                ndim = len(box) // 2
                yield box[:ndim]
                yield box[ndim:]
    return coordstring_bbox(corners())

def coordstring_bbox(coordinates: Iterable[Position]) -> list[float] | None:
    """ Return lower bounds followed by upper bounds, in coordinate axis order.
    Positions without an optional ordinate contribute only to their own axes.
    """
    lower = []
    upper = []
    missing = object()
    for axis in zip_longest(*coordinates, fillvalue=missing):
        values = (cast(Sequence[float], axis) if missing not in axis
                  else [cast(float, value) for value in axis if value is not missing])
        lower.append(min(values))
        upper.append(max(values))
    return lower + upper if lower else None

