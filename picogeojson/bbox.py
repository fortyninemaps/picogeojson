from collections.abc import Iterable, Iterator, Mapping, Sequence
from decimal import Decimal
from fractions import Fraction
from itertools import chain
from math import isfinite
from typing import Any, NamedTuple, cast

from ._typing import CRS, Coordinates, LineCoordinates, PolygonCoordinates, Position
from .crs import _supports_antimeridian_cutting
from .longitude import crosses_seam, longitude_coverage
from .polygon_clipping import prepare_polygon
from .types import (Feature, FeatureCollection, GeoJSONValue, Geometry, GeometryCollection,
                    SuppliedBounds)


class CoordinateSet(NamedTuple):
    kind: str
    coordinates: Coordinates
    geographic: bool

    def boxes(self, uncut: bool) -> Iterator[list[float]]:
        """Keep each connected path's entire longitude interval available."""
        if self.kind == "Point":
            p = cast(Position, self.coordinates)
            yield [*p, *p]
        elif self.kind.startswith("Multi"):
            for part in self.coordinates:
                yield from CoordinateSet(self.kind[5:], cast(Coordinates, part), self.geographic).boxes(uncut)
        elif self.kind == "LineString":
            box = coordstring_bbox(cast(LineCoordinates, self.coordinates))
            if box:
                yield box
        elif self.kind == "Polygon":
            rings = cast(PolygonCoordinates, self.coordinates)
            box = coordstring_bbox(chain.from_iterable(rings))
            if box:
                yield _geographic_polygon_bbox(rings, box) if uncut and self.geographic else box
        else:
            raise TypeError(f"type '{self.kind}' is not a geometry with a bbox")


def coordinate_sets(source: GeoJSONValue | Mapping[str, Any], crs: CRS | None = None,
                    output: Mapping[str, Any] | None = None) -> Iterator[CoordinateSet]:
    """Read coordinates from the output, retaining the source CRS even if omitted."""
    if isinstance(source, Mapping):
        kind = source["type"]
        crs = source.get("crs", crs)
        if kind == "Feature":
            if source["geometry"] is not None:
                yield from coordinate_sets(source["geometry"], crs)
        elif kind in ("GeometryCollection", "FeatureCollection"):
            for member in source["geometries" if kind == "GeometryCollection" else "features"]:
                yield from coordinate_sets(member, crs)
        else:
            yield CoordinateSet(kind, source["coordinates"], _supports_antimeridian_cutting(crs))
        return

    crs = source.crs if source.crs is not None else crs
    if isinstance(source, Feature):
        if source.geometry is not None:
            yield from coordinate_sets(source.geometry, crs, output["geometry"] if output else None)
    elif isinstance(source, (FeatureCollection, GeometryCollection)):
        members: Sequence[GeoJSONValue]
        if isinstance(source, FeatureCollection):
            members, key = source.features, "features"
        else:
            members, key = source.geometries, "geometries"
        for index, obj in enumerate(members):
            yield from coordinate_sets(obj, crs, output[key][index] if output else None)
    elif output is None:
        yield CoordinateSet(type(source).__name__, source.coordinates, _supports_antimeridian_cutting(crs))
    elif output["type"] != "GeometryCollection":
        # A collapsed polygon becomes an empty GeometryCollection.
        yield CoordinateSet(output["type"], output["coordinates"], _supports_antimeridian_cutting(crs))


def component_boxes(groups: Iterable[CoordinateSet], uncut: bool) -> tuple[bool, list[list[float]]]:
    geographic = True
    boxes: list[list[float]] = []
    for group in groups:
        geographic &= group.geographic
        boxes.extend(group.boxes(uncut))
    return geographic, boxes


def linear_bounds(boxes: list[list[float]]) -> list[float] | None:
    if not boxes:
        return None
    if len(boxes) == 1:
        return boxes[0]
    return coordstring_bbox(corner for b in boxes for corner in (b[:len(b)//2], b[len(b)//2:]))


def read_bounds(obj: GeoJSONValue, value: object) -> SuppliedBounds | None:
    """Retain an input box only if it encloses the geometry in every dimension."""
    if not isinstance(value, (list, tuple)) or len(value) < 4 or len(value) % 2:
        return None
    # Ignore malformed metadata, including numbers the JSON writer cannot encode.
    for v in value:
        if type(v) is int:
            if not -(2**63) <= v < 2**64:
                return None
        elif isinstance(v, Decimal) and not v.is_finite():
            return None
        elif not isinstance(v, (float, Decimal)) or not isfinite(v):
            return None
    geographic, boxes = component_boxes(coordinate_sets(obj), uncut=True)
    limits = linear_bounds(boxes)
    if limits is None or len(value) != len(limits):
        return None
    n = len(limits) // 2
    if geographic and not (-180 <= value[0] <= 180 and -180 <= value[n] <= 180
                           and -90 <= value[1] <= value[n + 1] <= 90):
        return None
    if any(value[i] > limits[i] or value[n + i] < limits[n + i] for i in range(1, n)):
        return None
    result = SuppliedBounds(tuple(value), tuple(limits), geographic)
    return result if result.covers_longitudes(boxes) else None


def bounds(groups: Iterable[CoordinateSet], *, uncut: bool = True,
           supplied: SuppliedBounds | None = None) -> list[float] | None:
    """Combine all component intervals before choosing a gap at the date line."""
    geographic, boxes = component_boxes(groups, uncut)
    box = linear_bounds(boxes)
    if box is None:
        return None
    # Interior points can enter a wrapped box's gap without changing the extrema.
    if (supplied is not None and geographic == supplied.geographic
            and tuple(box) == supplied.limits and supplied.covers_longitudes(boxes)):
        return list(supplied.values)
    if not geographic or len(boxes) == 1:
        return box
    ndim = len(box) // 2
    west, east = box[0], box[ndim]
    # Preserve the explicit seam edges of cut geometry and full-width caps.
    if (west < -180 or east > 180 or (west == -180 and east == 180)
            or not crosses_seam(west, east)):
        return box
    # RFC 7946 §5.2. Exclude the largest unoccupied gap on the circle.
    # Prefer the ordinary west-to-east interval in a tie. A connected
    # line or polygon can cover a gap between its own vertices.
    gap = 360 + Fraction(west) - Fraction(east)
    right = west
    for left, end in sorted((b[0], b[len(b)//2]) for b in boxes):
        if left > right:
            width = Fraction(left) - Fraction(right)
            if width > gap:
                gap = width
                box[0], box[ndim] = left, right
        right = max(right, end)
    return box


def geom_bbox(geom: Geometry) -> list[float] | None:
    return bounds(coordinate_sets(geom))


def feature_bbox(feature: Feature) -> list[float] | None:
    return bounds(coordinate_sets(feature))


def geometry_collection_bbox(coll: GeometryCollection) -> list[float] | None:
    return bounds(coordinate_sets(coll))


def feature_collection_bbox(coll: FeatureCollection) -> list[float] | None:
    return bounds(coordinate_sets(coll))


def geojson_bbox(data: Mapping[str, Any]) -> list[float] | None:
    """Return the bounds of the coordinates in a serialised GeoJSON object."""
    return bounds(coordinate_sets(data), uncut=False)


def _geographic_polygon_bbox(polygon: PolygonCoordinates, box: list[float]) -> list[float]:
    ndim = len(box) // 2
    if not crosses_seam(box[0], box[ndim]):
        return box
    coverage = longitude_coverage(polygon[0])
    if not coverage.full:
        return box
    box[0], box[ndim] = min(box[0], -180), max(box[ndim], 180)
    if coverage.winding == 1:
        box[ndim + 1] = max(box[ndim + 1], 90)
    elif coverage.winding == -1:
        box[1] = min(box[1], -90)
    if len(polygon) == 1:
        return box
    south, north = coverage.limits
    if south is None and north is None:
        return box
    for hole in polygon[1:]:
        winding = longitude_coverage(hole).winding
        # An uncut wide planar hole may look like a polar ring. It can
        # remove a pole only if that pole belongs to the exterior.
        if winding:
            if winding == -1 and north == 90:
                box[ndim + 1] = max(point[1] for point in hole)
            elif winding == 1 and south == -90:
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


def coordstring_bbox(coordinates: Iterable[Position]) -> list[float] | None:
    """ Return lower bounds followed by upper bounds, in coordinate axis order.
    Positions without an optional ordinate contribute only to their own axes.
    """
    positions = iter(coordinates)
    first = next(positions, None)
    if first is None:
        return None
    lower = list(first)
    upper = list(first)
    # Scan large paths without allocating a separate iterator per position.
    for point in positions:
        x, y = point[0], point[1]
        if x < lower[0]:
            lower[0] = x
        elif x > upper[0]:
            upper[0] = x
        if y < lower[1]:
            lower[1] = y
        elif y > upper[1]:
            upper[1] = y
        if len(point) > 2:
            for i in range(2, len(point)):
                value = point[i]
                if i == len(lower):
                    lower.append(value)
                    upper.append(value)
                elif value < lower[i]:
                    lower[i] = value
                elif value > upper[i]:
                    upper[i] = value
    return lower + upper

