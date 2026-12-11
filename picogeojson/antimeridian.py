# Implements antimeridian cutting
from fractions import Fraction
from itertools import pairwise
from typing import cast, overload

from ._typing import CRS, LineCoordinates, Position
from .crs import _require_antimeridian_cutting_crs
from .orientation import is_counterclockwise
from .longitude import crosses_seam
from .polygon_clipping import clip_polygon, clip_polygons
from .types import (Feature, FeatureCollection, GeoJSONValue, Geometry,
                    GeometryCollection, LineString, MultiLineString,
                    MultiPolygon, Polygon)


def _seam_towards(seam: float, longitude: float) -> float:
    return -seam if crosses_seam(seam, longitude) else seam


def _crossing_ordinates(start: Position, end: Position, seam: int) -> tuple[float, ...]:
    to_seam = abs(seam - start[0])
    from_seam = abs(-seam - end[0])
    try:
        span = to_seam + from_seam
        return tuple((from_seam * a + to_seam * b) / span for a, b in zip(start[1:], end[1:]))
    except TypeError:
        # Decimal and float operands cannot be mixed. Compute their common
        # interpolation parameter from the original longitudes.
        distance = abs(Fraction(seam) - Fraction(start[0]))
        t = distance / (distance + abs(-seam - Fraction(end[0])))
        return tuple(float(Fraction(a) + t * (Fraction(b) - Fraction(a))) for a, b in zip(start[1:], end[1:]))


def _split_line(coordinates: LineCoordinates) -> list[LineCoordinates]:
    """ Split a line with longitudes in [-180, 180] into continuous parts. """
    if (not any(crosses_seam(a[0], b[0]) for a, b in pairwise(coordinates))
            or any(abs(p[0]) > 180 for p in coordinates)):
        return [coordinates]

    start = coordinates[0]
    part: list[Position] = [start]
    parts: list[LineCoordinates] = []
    leading_seam = abs(start[0]) == 180

    for end in coordinates[1:]:
        if abs(end[0]) == 180:
            # A run along the seam stays on the side from which it arrived.
            seam = (part[-1][0] if abs(start[0]) == 180
                    else _seam_towards(end[0], start[0]))
            part.append(end if end[0] == seam else (seam, *end[1:]))
        elif abs(start[0]) == 180:
            seam = _seam_towards(start[0], end[0])
            if part[-1][0] != seam:
                if leading_seam:
                    # There is no arrival side, so use the departure side.
                    part = [(seam, *position[1:]) for position in part]
                else:
                    parts.append(part)
                    part = [(seam, *start[1:])]
            part.append(end)
            leading_seam = False
        elif crosses_seam(start[0], end[0]):
            seam = 180 if start[0] > 0 else -180
            crossing = _crossing_ordinates(start, end, seam)
            part.append((seam, *crossing))
            parts.append(part)
            part = [(-seam, *crossing), end]
        else:
            part.append(end)
        start = end

    parts.append(part)
    return parts


def _cut_multipolygon(obj: MultiPolygon, *, reuse_validated: bool = False) -> MultiPolygon:
    """Clip a MultiPolygon, allowing reuse when the caller has validated its rings."""
    coordinates = obj.coordinates
    polygons = clip_polygons(coordinates)
    if (reuse_validated and type(coordinates) is list and len(polygons) == len(coordinates)
            and all(part is polygon for part, polygon in zip(polygons, coordinates))
            and all(type(polygon) is list
                    and all(type(ring) is list and is_counterclockwise(ring) is not bool(index)
                            for index, ring in enumerate(polygon))
                    for polygon in coordinates)):
        return obj
    return MultiPolygon(polygons, obj.crs)


@overload
def antimeridian_cut(obj: Polygon | MultiPolygon) -> Polygon | MultiPolygon: ...

@overload
def antimeridian_cut(obj: LineString | MultiLineString) -> LineString | MultiLineString: ...

@overload
def antimeridian_cut(obj: Geometry) -> Geometry: ...

@overload
def antimeridian_cut(obj: Feature) -> Feature: ...

@overload
def antimeridian_cut(obj: FeatureCollection) -> FeatureCollection: ...

def antimeridian_cut(obj: GeoJSONValue) -> GeoJSONValue:
    """ Split geometries wherever they cross the antimeridian.

    Cutting requires CRS84 or the implicit GeoJSON default. A geometry with
    an unsupported CRS raises ValueError.

    A split promotes a LineString to a MultiLineString or a Polygon to a
    MultiPolygon.

    Touching the antimeridian may normalise seam longitudes without changing
    geometry type. Lines and rings follow the shorter longitude step, keeping
    the supplied direction for an exact half turn. Add intermediate vertices
    to specify a longer route. A band with vertical sides at both -180 and
    +180 and a complete parallel follows its literal span.
    Each shore of a strip can make any number of turns. A ring winding
    once around a pole takes its enclosed side from its direction, with
    filled area on its left. Cutting encodes the cap with pole vertices.
    A cut that cannot preserve the topology at float precision raises
    ValueError.
    """
    return _antimeridian_cut(obj, None)


def _antimeridian_cut(obj: GeoJSONValue, inherited_crs: CRS | None) -> GeoJSONValue:
    crs = obj.crs if obj.crs is not None else inherited_crs
    if isinstance(obj, GeometryCollection):
        geometries = [cast(Geometry, _antimeridian_cut(geom, crs)) for geom in obj.geometries]
        return GeometryCollection(geometries, obj.crs)
    if isinstance(obj, Feature):
        geometry = obj.geometry
        return Feature(cast(Geometry, _antimeridian_cut(geometry, crs))
                       if geometry is not None else None, obj.properties, obj.id, obj.crs)
    if isinstance(obj, FeatureCollection):
        features = [cast(Feature, _antimeridian_cut(f, crs)) for f in obj.features]
        return FeatureCollection(features, obj.crs)
    _require_antimeridian_cutting_crs(crs)

    if isinstance(obj, LineString):
        parts = _split_line(obj.coordinates)
        if len(parts) > 1:
            return MultiLineString(parts, obj.crs)
        if parts[0] is not obj.coordinates:
            return LineString(parts[0], obj.crs)
        return obj
    elif isinstance(obj, Polygon):
        polygons = clip_polygon(obj.coordinates)
        if len(polygons) > 1:
            return MultiPolygon(polygons, obj.crs)
        if polygons[0] is not obj.coordinates:
            return Polygon(polygons[0], obj.crs)
        return obj
    elif isinstance(obj, MultiLineString):
        parts = [part for line in obj.coordinates for part in _split_line(line)]
        return MultiLineString(parts, obj.crs)
    elif isinstance(obj, MultiPolygon):
        return _cut_multipolygon(obj)
    else:
        return obj
