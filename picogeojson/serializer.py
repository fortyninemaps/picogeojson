from collections.abc import Callable, Iterable
from decimal import Decimal
from fractions import Fraction
from os import PathLike
from typing import Any, SupportsRound, TypeAlias, TypeVar, cast, overload

import orjson

from ._typing import (CRS, Coordinates, FilePath, LineCoordinates, MultiPolygonCoordinates,
                      PolygonCoordinates, Writable, WritablePath)
from .antimeridian import antimeridian_cut, _cut_multipolygon, _split_line
from .bbox import geojson_bbox
from .crs import _require_antimeridian_cutting_crs, _supports_antimeridian_cutting
from .docstrings import docstring_insert
from .funcs import identity
from .polygon_clipping import _signed_area_twice
from .types import (CoordinateGeometry, Feature, FeatureCollection, GeoJSONValue,
                    Geometry, GeometryCollection, LineString, MultiLineString,
                    MultiPolygon, Polygon)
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
        geometry type. Cutting a polygon that winds around a pole or has an
        ambiguous cut raises ValueError.

    write_bbox
        Attempt to write a `bbox` member (default True).

    write_crs
        Writes legacy CRS declarations, including overrides on nested members
        (default False).

    precision
        If set, rounds output coordinates and drops polygon parts and holes
        whose rings have zero area after rounding. If all parts are dropped,
        the polygon is written as an empty GeometryCollection.
    """

@docstring_insert(serializer_args)
class Serializer:
    """ Convert geometries and features to GeoJSON.

    Usage

        serializer = Serializer(antimeridian_cutting=True)
        json_string = serializer(geom)

    {}"""
    def __init__(self, antimeridian_cutting: bool | None = None, write_bbox: bool = True,
                 write_crs: bool = False, precision: int | None = None) -> None:
        self.antimeridian_cutting = antimeridian_cutting
        self.write_bbox = write_bbox
        self.write_crs = write_crs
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
        return self._coordinate_geometry_asdict(geom, root, geom.crs)

    def _geometry_member_asdict(self, geom: Geometry, inherited_crs: CRS | None) -> dict[str, Any]:
        if geom.crs is not None or inherited_crs is None:
            data = self.geojson_asdict(geom, root=False)
        elif isinstance(geom, GeometryCollection):
            data = self._geometry_collection_asdict(geom, root=True, crs=inherited_crs)
        else:
            data = self._coordinate_geometry_asdict(geom, root=False, crs=inherited_crs)
        self._add_member_crs(data, geom.crs, inherited_crs)
        return data

    def _coordinate_geometry_asdict(self, geom: CoordinateGeometry, root: bool,
                                    crs: CRS | None) -> dict[str, Any]:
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
            coordinates = self.prepare_coords(validated_coordinates)

        if coordinates is not validated_coordinates:
            validate_coordinates(geometry_type, coordinates)
        if self.prepare_coords is not identity and geometry_type in ("Polygon", "MultiPolygon"):
            polygons = (cast(MultiPolygonCoordinates, coordinates) if geometry_type == "MultiPolygon"
                        else (cast(PolygonCoordinates, coordinates),))
            polygon_parts = [
                [shell, *(hole for hole in holes if _has_rounded_area(hole))]
                for shell, *holes in polygons
                if _has_rounded_area(shell)
            ]
            if not polygon_parts:
                return self.geometry_collection_asdict(GeometryCollection([], geom.crs), root)
            if original_type == "Polygon" and len(polygon_parts) == 1:
                geometry_type = "Polygon"
                coordinates = polygon_parts[0]
            else:
                coordinates = polygon_parts

        d: dict[str, Any] = {"type": geometry_type, "coordinates": coordinates}
        self._add_bbox(d, root)
        if root and self.write_crs and (geom.crs is not None):
            d["crs"] = geom.crs
        return d

    def _prepare_line_parts(self, coordinates: LineCoordinates) -> list[LineCoordinates]:
        parts = [cast(LineCoordinates, self.prepare_coords(part)) for part in _split_line(coordinates)]
        if len(parts) == 1 or self.prepare_coords is identity:
            return parts

        # Rounding can collapse a short fragment at the seam.
        noncollapsed = [part for part in parts if any(p != part[0] for p in part[1:])]
        # Keep one fragment if the whole source line rounds to a single point.
        return noncollapsed or parts[:1]

    def _add_bbox(self, data: dict[str, Any], root: bool) -> None:
        if root and self.write_bbox:
            bb = geojson_bbox(data)
            if bb is not None:
                data["bbox"] = bb

    def _add_member_crs(self, data: dict[str, Any], crs: CRS | None,
                        inherited_crs: CRS | None) -> None:
        if self.write_crs and crs is not None:
            if crs == inherited_crs:
                data.pop("crs", None)
            else:
                data["crs"] = crs

    def feature_asdict(self, feature: Feature, root: bool = True) -> dict[str, Any]:
        return self._feature_asdict(feature, root, feature.crs)

    def _feature_asdict(self, feature: Feature, root: bool, crs: CRS | None) -> dict[str, Any]:
        geometry = feature.geometry
        d: dict[str, Any] = {
            "type": "Feature",
            "geometry": self._geometry_member_asdict(geometry, crs) if geometry is not None else None,
            "properties": feature.properties,
        }

        if feature.id is not None:
            d["id"] = feature.id

        self._add_bbox(d, root)
        if root and self.write_crs and (feature.crs is not None):
            d["crs"] = feature.crs
        return d

    def geometry_collection_asdict(self, coll: GeometryCollection, root: bool = True) -> dict[str, Any]:
        return self._geometry_collection_asdict(coll, root, coll.crs)

    def _geometry_collection_asdict(self, coll: GeometryCollection, root: bool,
                                    crs: CRS | None) -> dict[str, Any]:
        d: dict[str, Any] = {"type": "GeometryCollection",
             "geometries": [self._geometry_member_asdict(g, crs) for g in coll.geometries]}

        self._add_bbox(d, root)
        if root and self.write_crs and (coll.crs is not None):
            d["crs"] = coll.crs
        return d

    def feature_collection_asdict(self, coll: FeatureCollection, root: bool = True) -> dict[str, Any]:
        features = []
        for feature in coll.features:
            if feature.crs is not None or coll.crs is None:
                member = self.feature_asdict(feature, root=False)
            else:
                member = self._feature_asdict(feature, root=False, crs=coll.crs)
            self._add_member_crs(member, feature.crs, coll.crs)
            features.append(member)
        d: dict[str, Any] = {"type": "FeatureCollection", "features": features}

        self._add_bbox(d, root=True)
        if root and self.write_crs and (coll.crs is not None):
            d["crs"] = coll.crs
        return d

@docstring_insert(serializer_args)
def todict(geom: GeoJSONValue, *, antimeridian_cutting: bool | None = None, write_bbox: bool = True,
           write_crs: bool = False, precision: int | None = None) -> dict[str, Any]:
    """ Build a GeoJSON representation of *geom*.
    {} """
    s = Serializer(antimeridian_cutting, write_bbox, write_crs, precision)
    return s.geojson_asdict(geom)

@docstring_insert(serializer_args)
def tostring(geom: GeoJSONValue, *, antimeridian_cutting: bool | None = None, write_bbox: bool = True,
             write_crs: bool = False, precision: int | None = None) -> str:
    """ Encode *geom* as GeoJSON.
    {} """
    s = Serializer(antimeridian_cutting, write_bbox, write_crs, precision)
    return s(geom)

@docstring_insert(serializer_args)
def tofile(geom: GeoJSONValue, f: _Destination, *, antimeridian_cutting: bool | None = None,
           write_bbox: bool = True, write_crs: bool = False,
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


def _has_rounded_area(ring: LineCoordinates) -> bool:
    # Use exact decimal values so rounding onto a sloped line gives zero area.
    xy = [tuple(Fraction(value if isinstance(value, int) else str(value))
                for value in point[:2]) for point in ring]
    return _signed_area_twice(xy) != 0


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

