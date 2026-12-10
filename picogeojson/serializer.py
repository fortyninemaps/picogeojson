from collections.abc import Callable, Iterable, Sequence
from decimal import Decimal
from fractions import Fraction
from math import gcd
from os import PathLike
from typing import Any, SupportsRound, TypeAlias, TypeVar, cast, overload

import orjson

from ._typing import (CRS, Coordinates, FilePath, LineCoordinates, MultiPolygonCoordinates,
                      PolygonCoordinates, Position, Writable, WritablePath)
from .antimeridian import antimeridian_cut, _cut_multipolygon, _split_line
from .bbox import _uncut_geojson_bbox, geojson_bbox
from .crs import _require_antimeridian_cutting_crs, _supports_antimeridian_cutting
from .docstrings import docstring_insert
from .funcs import identity
from .polygon_clipping import _crosses_seam, _longitude_winding, _output_number_converter, _signed_area_twice
from .types import (CoordinateGeometry, Feature, FeatureCollection, GeoJSONValue,
                    Geometry, GeometryCollection, LineString, MultiLineString,
                    MultiPolygon, Polygon, _planar_polygon_rings)
from .validators import validate_coordinates


_Destination: TypeAlias = FilePath | Writable | WritablePath
_T = TypeVar("_T")


def _encode_decimal(value: object) -> float:
    if isinstance(value, Decimal):
        return float(value)
    raise TypeError


serializer_args = """
    Parameters
    ----------
    antimeridian_cutting
        None (default) cuts geometries spanning the dateline if they use CRS84
        or the implicit GeoJSON default. True also raises ValueError for
        unsupported CRSs. False disables cutting. A split can change the
        geometry type. Cutting encodes polar caps and multi-turn strips in
        their coordinates. A cut that cannot preserve distinct boundaries
        at the output precision raises ValueError.

    write_bbox
        Attempt to write a `bbox` member (default True).

    write_crs
        False omits CRS metadata. True writes legacy CRS declarations at the
        highest shared scope. None (default) writes alternative CRSs and any
        overrides needed to preserve the effective CRS of nested members.

    precision
        If set, rounds output coordinates and drops polygon parts and holes
        whose rings have zero area after rounding. If all parts are dropped,
        the polygon is written as an empty GeometryCollection. A rounded
        edge that needs a collinear subdivision to keep its longitude
        direction must have room for it on the requested decimal grid.
    """

@docstring_insert(serializer_args)
class Serializer:
    """ Convert geometries and features to GeoJSON.

    Usage

        serializer = Serializer(antimeridian_cutting=True)
        json_string = serializer(geom)

    {}"""
    def __init__(self, antimeridian_cutting: bool | None = None, write_bbox: bool = True,
                 write_crs: bool | None = None, precision: int | None = None) -> None:
        self.antimeridian_cutting = antimeridian_cutting
        self.write_bbox = write_bbox
        self.write_crs = write_crs
        self._precision = precision
        self.prepare_coords: Callable[[Coordinates], Coordinates]
        if precision is None:
            self.prepare_coords = identity
        else:
            digits = precision
            self.prepare_coords = lambda cx: fixed_precision(cx, digits)
        return

    def __call__(self, geom: GeoJSONValue) -> str:
        return orjson.dumps(self.geojson_asdict(geom), default=_encode_decimal).decode("utf-8")

    def geojson_asdict(self, geom: GeoJSONValue, root: bool = True) -> dict[str, Any]:
        if isinstance(geom, Feature):
            return self.feature_asdict(geom)
        if isinstance(geom, GeometryCollection):
            return self.geometry_collection_asdict(geom)
        if isinstance(geom, FeatureCollection):
            return self.feature_collection_asdict(geom)
        return self._coordinate_geometry_asdict(geom, root, None)

    def _geometry_member_asdict(self, geom: Geometry, inherited_crs: CRS | None) -> dict[str, Any]:
        if inherited_crs is None or (self.write_crs is False and geom.crs is not None):
            return self.geojson_asdict(geom, root=False)
        if isinstance(geom, GeometryCollection):
            return self._geometry_collection_asdict(geom, root=True, inherited_crs=inherited_crs)
        return self._coordinate_geometry_asdict(geom, root=False, inherited_crs=inherited_crs)

    def _coordinate_geometry_asdict(self, geom: CoordinateGeometry, root: bool,
                                    inherited_crs: CRS | None) -> dict[str, Any]:
        crs = geom.crs if geom.crs is not None else inherited_crs
        cut = self.antimeridian_cutting
        if cut is None:
            cut = _supports_antimeridian_cutting(crs)
        elif cut:
            _require_antimeridian_cutting_crs(crs)
        original_type = geometry_type = type(geom).__name__
        validated_coordinates: Coordinates = geom.coordinates
        validate_coordinates(geometry_type, validated_coordinates)
        coordinates: Coordinates
        if cut and geometry_type == "LineString":
            parts = self._prepare_line_parts(cast(LineString, geom).coordinates)
            if len(parts) == 1:
                coordinates = parts[0]
            else:
                geometry_type = "MultiLineString"
                coordinates = parts
        elif cut and geometry_type == "MultiLineString":
            coordinates = [part for line in cast(MultiLineString, geom).coordinates
                           for part in self._prepare_line_parts(line)]
        else:
            if cut and isinstance(geom, MultiPolygon):
                clipped = _cut_multipolygon(geom, reuse_validated=True)
                if clipped is geom:
                    # Keep polygon and ring lists in todict() independent of the geometry.
                    validated_coordinates = [[list(ring) for ring in polygon]
                                             for polygon in geom.coordinates]
                else:
                    validated_coordinates = clipped.coordinates
            elif cut and geometry_type == "Polygon":
                geom = antimeridian_cut(cast(Polygon, geom))
                geometry_type = type(geom).__name__
                validated_coordinates = geom.coordinates
            elif not cut and crs is not None and (
                isinstance(geom, (Polygon, MultiPolygon)) and not _supports_antimeridian_cutting(crs)
            ):
                if isinstance(geom, Polygon):
                    validated_coordinates = _planar_polygon_rings(geom.coordinates)
                else:
                    validated_coordinates = [_planar_polygon_rings(polygon)
                                             for polygon in geom.coordinates]
            coordinates = self.prepare_coords(validated_coordinates)

        if coordinates is not validated_coordinates:
            validate_coordinates(geometry_type, coordinates)
        if self.prepare_coords is not identity and geometry_type in ("Polygon", "MultiPolygon"):
            polygons = (cast(MultiPolygonCoordinates, coordinates) if geometry_type == "MultiPolygon"
                        else (cast(PolygonCoordinates, coordinates),))
            polar = self.antimeridian_cutting is False and _supports_antimeridian_cutting(crs)
            polygon_parts = [
                [shell, *(hole for hole in holes if _has_rounded_area(hole, polar))]
                for shell, *holes in polygons
                if _has_rounded_area(shell, polar)
            ]
            if cut and self._precision is not None:
                polygon_parts = [[_short_rounded_edges(ring, self._precision) for ring in part]
                                 for part in polygon_parts]
            if not polygon_parts:
                return self._geometry_collection_asdict(GeometryCollection([], geom.crs),
                                                        root, inherited_crs)
            if original_type == "Polygon" and len(polygon_parts) == 1:
                geometry_type = "Polygon"
                coordinates = polygon_parts[0]
            else:
                coordinates = polygon_parts

        d: dict[str, Any] = {"type": geometry_type, "coordinates": coordinates}
        self._add_bbox(d, root, geom, crs)
        self._add_crs(d, crs, inherited_crs)
        return d

    def _prepare_line_parts(self, coordinates: LineCoordinates) -> list[LineCoordinates]:
        parts = [cast(LineCoordinates, self.prepare_coords(part)) for part in _split_line(coordinates)]
        if len(parts) == 1 or self.prepare_coords is identity:
            return parts

        # Rounding can collapse a short fragment at the seam.
        noncollapsed = [part for part in parts if any(p != part[0] for p in part[1:])]
        # Keep one fragment if the whole source line rounds to a single point.
        return noncollapsed or parts[:1]

    def _add_bbox(self, data: dict[str, Any], root: bool, source: GeoJSONValue,
                  crs: CRS | None) -> None:
        if root and self.write_bbox:
            bb = (_uncut_geojson_bbox(data, source, crs) if self.antimeridian_cutting is False
                  else geojson_bbox(data))
            if bb is not None:
                data["bbox"] = bb

    def _add_crs(self, data: dict[str, Any], crs: CRS | None, inherited_crs: CRS | None,
                 members: Sequence[dict[str, Any]] = ()) -> None:
        if self.write_crs is False:
            return

        # Each member has already omitted the CRS it inherits from this object.
        # Matching declarations can move up one level with their overrides intact.
        if len(members) == 1:
            shared_crs = members[0].get("crs")
            if shared_crs is not None:
                crs = shared_crs
                del members[0]["crs"]
        elif members:
            shared_crs = members[0].get("crs")
            if shared_crs is None and crs is None and self.write_crs is True:
                shared_crs = next((member["crs"] for member in members if "crs" in member), None)
            if shared_crs is not None:
                fallback = crs
                if fallback is None and _supports_antimeridian_cutting(shared_crs):
                    fallback = shared_crs
                if all(member.get("crs", fallback) == shared_crs for member in members):
                    crs = shared_crs
                    for member in members:
                        member.pop("crs", None)

        if crs is not None and crs != inherited_crs and (
            self.write_crs or not _supports_antimeridian_cutting(crs)
            or not _supports_antimeridian_cutting(inherited_crs)
        ):
            data["crs"] = crs

    def feature_asdict(self, feature: Feature, root: bool = True) -> dict[str, Any]:
        return self._feature_asdict(feature, root, None)

    def _feature_asdict(self, feature: Feature, root: bool, inherited_crs: CRS | None) -> dict[str, Any]:
        crs = feature.crs if feature.crs is not None else inherited_crs
        geometry = feature.geometry
        member = self._geometry_member_asdict(geometry, crs) if geometry is not None else None
        d: dict[str, Any] = {
            "type": "Feature",
            "geometry": member,
            "properties": feature.properties,
        }

        if feature.id is not None:
            d["id"] = feature.id

        self._add_bbox(d, root, feature, crs)
        self._add_crs(d, crs, inherited_crs, (member,) if member is not None else ())
        return d

    def geometry_collection_asdict(self, coll: GeometryCollection, root: bool = True) -> dict[str, Any]:
        return self._geometry_collection_asdict(coll, root, None)

    def _geometry_collection_asdict(self, coll: GeometryCollection, root: bool,
                                    inherited_crs: CRS | None) -> dict[str, Any]:
        crs = coll.crs if coll.crs is not None else inherited_crs
        members = [self._geometry_member_asdict(g, crs) for g in coll.geometries]
        d: dict[str, Any] = {"type": "GeometryCollection",
                             "geometries": members}

        self._add_bbox(d, root, coll, crs)
        self._add_crs(d, crs, inherited_crs, members)
        return d

    def feature_collection_asdict(self, coll: FeatureCollection, root: bool = True) -> dict[str, Any]:
        features = []
        for feature in coll.features:
            if coll.crs is None or (self.write_crs is False and feature.crs is not None):
                member = self.feature_asdict(feature, root=False)
            else:
                member = self._feature_asdict(feature, root=False, inherited_crs=coll.crs)
            features.append(member)
        d: dict[str, Any] = {"type": "FeatureCollection", "features": features}

        self._add_bbox(d, True, coll, coll.crs)
        self._add_crs(d, coll.crs, None, features)
        return d

@docstring_insert(serializer_args)
def todict(geom: GeoJSONValue, *, antimeridian_cutting: bool | None = None, write_bbox: bool = True,
           write_crs: bool | None = None, precision: int | None = None) -> dict[str, Any]:
    """ Build a GeoJSON representation of *geom*.
    {} """
    s = Serializer(antimeridian_cutting, write_bbox, write_crs, precision)
    return s.geojson_asdict(geom)

@docstring_insert(serializer_args)
def tostring(geom: GeoJSONValue, *, antimeridian_cutting: bool | None = None, write_bbox: bool = True,
             write_crs: bool | None = None, precision: int | None = None) -> str:
    """ Encode *geom* as GeoJSON.
    {} """
    s = Serializer(antimeridian_cutting, write_bbox, write_crs, precision)
    return s(geom)

@docstring_insert(serializer_args)
def tofile(geom: GeoJSONValue, f: _Destination, *, antimeridian_cutting: bool | None = None,
           write_bbox: bool = True, write_crs: bool | None = None,
           precision: int | None = None) -> None:
    """ Write *geom* as GeoJSON.
    {} """
    data = tostring(geom, antimeridian_cutting=antimeridian_cutting, write_bbox=write_bbox,
                    write_crs=write_crs, precision=precision)
    if hasattr(f, "write"):
        cast(Writable, f).write(data)
    elif isinstance(f, (str, bytes, PathLike, int)):
        with open(f, "w", encoding="utf-8") as fobj:
            fobj.write(data)
    else:
        with cast(WritablePath, f).open("w") as fobj:
            fobj.write(data)


def _has_rounded_area(ring: LineCoordinates, polar: bool) -> bool:
    # Use exact decimal values so rounding onto a sloped line gives zero area.
    xy = [tuple(Fraction(value if isinstance(value, int) else str(value))
                for value in point[:2]) for point in ring]
    return _signed_area_twice(xy) != 0 or (polar and _longitude_winding(ring) in (-1, 1))


def _short_rounded_edges(ring: LineCoordinates, digits: int) -> LineCoordinates:
    """Keep a rounded edge from switching hemispheres on the next read."""
    result: list[Position] | None = None
    for i, (a, b) in enumerate(zip(ring, ring[1:])):
        if -180 <= a[0] <= 180 and -180 <= b[0] <= 180 and _crosses_seam(a[0], b[0]):
            if result is None:
                result = list(ring[:i + 1])
            start = tuple(Fraction(str(v)) for v in a)
            delta = tuple(Fraction(str(v)) - u for u, v in zip(start, b))
            scale = Fraction(10) ** digits
            # The lattice points on a segment divide it into gcd(dx, dy)
            # equal steps. An off-line knot could close a narrow strip.
            steps = gcd(int(delta[0] * scale), int(delta[1] * scale))
            if steps < 2:
                raise ValueError("rounded polygon edge cannot be subdivided at the requested precision")
            as_number = _output_number_converter((ring,))
            for step in sorted({steps // 2, (steps + 1) // 2}):
                point = [as_number(round(v + d * step / steps, digits)) for v, d in zip(start, delta)]
                result.append(point)
        if result is not None:
            result.append(b)
    return ring if result is None else result


@overload
def fixed_precision(A: Iterable[Any], prec: int = 6) -> list[Any]: ...

@overload
def fixed_precision(A: SupportsRound[_T], prec: int = 6) -> _T: ...

def fixed_precision(A: Iterable[Any] | SupportsRound[_T], prec: int = 6) -> list[Any] | _T:
    """ Recursively convert nested iterables or coordinates to nested lists at
    fixed precision. """
    if hasattr(A, '__iter__'):
        return [fixed_precision(el, prec=prec) for el in cast(Iterable[Any], A)]
    else:
        return round(cast(SupportsRound[_T], A), prec)

