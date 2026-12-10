from collections.abc import Iterable, Iterator, Mapping, Sequence
from itertools import chain, zip_longest
from typing import Any, cast

from ._typing import (CRS, Coordinates, LineCoordinates, MultiPolygonCoordinates,
                      PolygonCoordinates, Position)
from .crs import _supports_antimeridian_cutting
from .polygon_clipping import (crosses_seam, _longitude_winding, frame_latitudes,
                               longitude_coverage, prepare_polygon)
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
        polygons = cast(MultiPolygonCoordinates, coordinates)
        if polar:
            return _combine_bboxes(_coordinate_bbox("Polygon", part, polar=True) for part in polygons)
        positions = chain.from_iterable(chain.from_iterable(polygons))
    else:
        raise TypeError("type '{}' is not a geometry with a bbox".format(geometry_type))
    box = coordstring_bbox(positions)
    if polar and box is not None and geometry_type == "Polygon":
        return _geographic_polygon_bbox(cast(PolygonCoordinates, coordinates), box)
    return box


def _geographic_polygon_bbox(polygon: PolygonCoordinates, box: list[float]) -> list[float]:
    ndim = len(box) // 2
    if not crosses_seam(box[0], box[ndim]):
        return box
    pole, covers_all = longitude_coverage(polygon[0])
    if not covers_all:
        return box
    box[0], box[ndim] = min(box[0], -180), max(box[ndim], 180)
    if pole == 1:
        box[ndim + 1] = max(box[ndim + 1], 90)
    elif pole == -1:
        box[1] = min(box[1], -90)
    if len(polygon) == 1:
        return box
    frame = frame_latitudes(polygon[0])
    if frame is None and pole not in (-1, 1):
        return box

    south = frame[0] if frame else (-90 if pole == -1 else None)
    north = frame[1] if frame else (90 if pole == 1 else None)
    for hole in polygon[1:]:
        hole_frame = frame_latitudes(hole)
        if hole_frame:
            if hole_frame[1] == north:
                box[ndim + 1] = hole_frame[0]
            if hole_frame[0] == south:
                box[1] = hole_frame[1]
            continue
        winding = _longitude_winding(hole)
        if winding == -1:
            box[ndim + 1] = max(point[1] for point in hole)
        elif winding == 1:
            box[1] = min(point[1] for point in hole)
        elif any(a[1] in (south, north) and a[1] == b[1] and a[0] != b[0]
                 for a, b in zip(hole, hole[1:])):
            # Holes with boundary intervals on a limiting parallel can remove
            # the entire parallel. Bound the surviving exterior cycles.
            parts = prepare_polygon(polygon).exact_parts
            if parts is not None:
                latitudes = [p[1] for part in parts for p in part[0]]
                for axis, value in ((1, min(latitudes)), (ndim + 1, max(latitudes))):
                    box[axis] = next((p[1] for ring in polygon for p in ring
                                      if p[1] == value), float(value))
                break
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

