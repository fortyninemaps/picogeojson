from collections.abc import Callable, Iterable
from fractions import Fraction
from typing import Any, SupportsRound, TypeAlias, TypeVar, cast, overload

import ujson

from ._typing import (Coordinates, FilePath, LineCoordinates, MultiPolygonCoordinates,
                      PolygonCoordinates, Writable, WritablePath)
from .antimeridian import antimeridian_cut, _split_line
from .bbox import geojson_bbox
from .docstrings import docstring_insert
from .funcs import identity
from .polygon_clipping import _signed_area_twice
from .types import (Feature, FeatureCollection, GeoJSONValue,
                    GeometryCollection, LineString, MultiLineString,
                    MultiPolygon, Polygon)
from .validators import validate_coordinates


_Destination: TypeAlias = FilePath | Writable | WritablePath
_T = TypeVar("_T")

serializer_args = """
    Parameters
    ----------
    antimeridian_cutting
        Indicates whether geometries spanning the dateline should be split,
        possibly changing type in the process (e.g. LineString to
        MultiLineString) (default True). A polygon that winds around a pole or
        has an ambiguous cut raises ValueError when cutting is enabled.

    write_bbox
        Attempt to write a `bbox` member (default True).

    write_crs
        Causes geometries and features to have a `crs` member (default False).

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
    def __init__(self, antimeridian_cutting: bool = True, write_bbox: bool = True,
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
        return ujson.dumps(self.geojson_asdict(geom), indent=0)

    def geojson_asdict(self, geom: GeoJSONValue, root: bool = True) -> dict[str, Any]:
        if isinstance(geom, Feature):
            return self.feature_asdict(geom)
        if isinstance(geom, GeometryCollection):
            return self.geometry_collection_asdict(geom)
        if isinstance(geom, FeatureCollection):
            return self.feature_collection_asdict(geom)

        original_type = geometry_type = type(geom).__name__
        validate_coordinates(geometry_type, geom.coordinates)
        coordinates: Coordinates
        if self.antimeridian_cutting and geometry_type == "LineString":
            parts = self._prepare_line_parts(cast(LineString, geom).coordinates)
            if len(parts) == 1:
                coordinates = parts[0]
            else:
                geometry_type = "MultiLineString"
                coordinates = parts
        elif self.antimeridian_cutting and geometry_type == "MultiLineString":
            coordinates = [part for line in cast(MultiLineString, geom).coordinates
                           for part in self._prepare_line_parts(line)]
        else:
            if self.antimeridian_cutting and geometry_type in ("Polygon", "MultiPolygon"):
                geom = antimeridian_cut(cast(Polygon | MultiPolygon, geom))
                geometry_type = type(geom).__name__
            coordinates = self.prepare_coords(geom.coordinates)

        if coordinates is not geom.coordinates:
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

    def feature_asdict(self, feature: Feature, root: bool = True) -> dict[str, Any]:
        geometry = feature.geometry
        d: dict[str, Any] = {"type": "Feature",
             "geometry": self.geojson_asdict(geometry, root=False) if geometry is not None else None,
             "properties": feature.properties}

        if feature.id is not None:
            d["id"] = feature.id

        self._add_bbox(d, root)
        if root and self.write_crs and (feature.crs is not None):
            d["crs"] = feature.crs
        return d

    def geometry_collection_asdict(self, coll: GeometryCollection, root: bool = True) -> dict[str, Any]:
        d: dict[str, Any] = {"type": "GeometryCollection",
             "geometries": [self.geojson_asdict(g, root=False)
                            for g in coll.geometries]}

        self._add_bbox(d, root)
        if root and self.write_crs and (coll.crs is not None):
            d["crs"] = coll.crs
        return d

    def feature_collection_asdict(self, coll: FeatureCollection, root: bool = True) -> dict[str, Any]:
        d: dict[str, Any] = {"type": "FeatureCollection",
             "features": [self.feature_asdict(f, root=False) for f in coll.features]}

        self._add_bbox(d, root=True)
        if root and self.write_crs and (coll.crs is not None):
            d["crs"] = coll.crs
        return d

@docstring_insert(serializer_args)
def todict(geom: GeoJSONValue, *, antimeridian_cutting: bool = True, write_bbox: bool = True,
           write_crs: bool = False, precision: int | None = None) -> dict[str, Any]:
    """ Build a GeoJSON representation of *geom*.
    {} """
    s = Serializer(antimeridian_cutting, write_bbox, write_crs, precision)
    return s.geojson_asdict(geom)

@docstring_insert(serializer_args)
def tostring(geom: GeoJSONValue, *, antimeridian_cutting: bool = True, write_bbox: bool = True,
             write_crs: bool = False, precision: int | None = None) -> str:
    """ Encode *geom* as GeoJSON.
    {} """
    s = Serializer(antimeridian_cutting, write_bbox, write_crs, precision)
    return s(geom)

@docstring_insert(serializer_args)
def tofile(geom: GeoJSONValue, f: _Destination, *, antimeridian_cutting: bool = True,
           write_bbox: bool = True, write_crs: bool = False, precision: int | None = None) -> None:
    """ Write *geom* as GeoJSON.
    {} """
    data = tostring(geom, antimeridian_cutting=antimeridian_cutting, write_bbox=write_bbox,
                    write_crs=write_crs, precision=precision)
    if hasattr(f, "write"):
        cast(Writable, f).write(data)
    elif hasattr(f, "open"):
        with cast(WritablePath, f).open("w") as fobj:
            fobj.write(data)
    else:
        with open(cast(FilePath, f), "w") as fobj:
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

