from collections.abc import Iterable, Iterator, Mapping, Sequence
from itertools import chain, zip_longest
from typing import Any, cast

from ._typing import (CRS, Coordinates, LineCoordinates, MultiPolygonCoordinates,
                      PolygonCoordinates, Position)
from .crs import _supports_antimeridian_cutting
from .polygon_clipping import _crosses_seam, _is_world_frame, _longitude_winding
from .types import Feature, FeatureCollection, GeoJSONValue, Geometry, GeometryCollection

def _coordinate_bbox(geometry_type: str, coordinates: Coordinates, *,
                     polar: bool = False) -> list[float] | None:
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
    box = coordstring_bbox(positions)
    if polar and box is not None and geometry_type in ("Polygon", "MultiPolygon"):
        ndim = len(box) // 2
        if _crosses_seam(box[0], box[ndim]):
            polygons = (cast(MultiPolygonCoordinates, coordinates) if geometry_type == "MultiPolygon"
                        else (cast(PolygonCoordinates, coordinates),))
            for polygon in polygons:
                pole = _longitude_winding(polygon[0])
                if pole in (-1, 1):
                    box[0], box[ndim] = min(box[0], -180), max(box[ndim], 180)
                    if not any(_longitude_winding(hole) == -pole for hole in polygon[1:]):
                        if pole > 0:
                            box[ndim + 1] = max(box[ndim + 1], 90)
                        else:
                            box[1] = min(box[1], -90)
                elif len(polygon) > 1 and _is_world_frame(polygon[0]):
                    if geometry_type == "MultiPolygon":
                        # A hole can lower one member's upper latitude. Combine
                        # individual boxes so its neighbours keep their extents.
                        return _combine_bboxes(_coordinate_bbox("Polygon", part, polar=True)
                                               for part in polygons)
                    for hole in polygon[1:]:
                        winding = _longitude_winding(hole)
                        if winding == -1:  # removes the north cap
                            box[ndim + 1] = max(point[1] for point in hole)
                        elif winding == 1:  # removes the south cap
                            box[1] = min(point[1] for point in hole)
    return box

def geom_bbox(geom: Geometry) -> list[float] | None:
    return _geom_bbox(geom, None)

def _geom_bbox(geom: Geometry, inherited_crs: CRS | None) -> list[float] | None:
    geometry_type = type(geom).__name__
    if isinstance(geom, GeometryCollection):
        crs = geom.crs if geom.crs is not None else inherited_crs
        return _combine_bboxes(_geom_bbox(member, crs) for member in geom.geometries)
    if not hasattr(geom, "coordinates"):
        raise TypeError("type '{}' is not a geometry with a bbox".format(geometry_type))
    crs = geom.crs if geom.crs is not None else inherited_crs
    return _coordinate_bbox(geometry_type, geom.coordinates,
                            polar=_supports_antimeridian_cutting(crs))

def feature_bbox(feature: Feature) -> list[float] | None:
    return _feature_bbox(feature, None)

def _feature_bbox(feature: Feature, inherited_crs: CRS | None) -> list[float] | None:
    geometry = feature.geometry
    crs = feature.crs if feature.crs is not None else inherited_crs
    return _geom_bbox(geometry, crs) if geometry is not None else None

def geometry_collection_bbox(coll: GeometryCollection) -> list[float] | None:
    return _geom_bbox(coll, None)

def feature_collection_bbox(coll: FeatureCollection) -> list[float] | None:
    return _combine_bboxes(_feature_bbox(feature, coll.crs) for feature in coll.features)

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

def _uncut_geojson_bbox(data: Mapping[str, Any], source: GeoJSONValue,
                        crs: CRS | None) -> list[float] | None:
    # Use the output coordinates (which may have been rounded) and the
    # source's effective CRS, even if CRS declarations are omitted.
    if isinstance(source, Feature):
        geometry = source.geometry
        if geometry is None:
            return None
        return _uncut_geojson_bbox(data["geometry"], geometry,
                                  geometry.crs if geometry.crs is not None else crs)
    if isinstance(source, (GeometryCollection, FeatureCollection)):
        members: Sequence[GeoJSONValue]
        if isinstance(source, GeometryCollection):
            members, outputs = source.geometries, data["geometries"]
        else:
            members, outputs = source.features, data["features"]
        return _combine_bboxes(_uncut_geojson_bbox(output, member,
                              member.crs if member.crs is not None else crs)
                               for output, member in zip(outputs, members))
    geometry_type = data["type"]
    if geometry_type == "GeometryCollection":
        # A polygon whose rings collapsed during precision rounding.
        return None
    return _coordinate_bbox(geometry_type, data["coordinates"],
                            polar=_supports_antimeridian_cutting(crs))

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

