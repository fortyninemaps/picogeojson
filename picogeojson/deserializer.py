import copy
from collections.abc import Mapping
from os import PathLike
from typing import Any, TypeAlias, TypeVar, cast

import orjson

from .types import (Point, LineString, Polygon,
                    MultiPoint, MultiLineString, MultiPolygon,
                    GeometryCollection, Feature, FeatureCollection,
                    Geometry, GeoJSONValue)

from ._typing import CRS, FilePath, Readable, ReadablePath
from .bbox import read_bounds
from .crs import DEFAULTCRS

from .geojson import GeoJSON

from .docstrings import docstring_insert
from .validators import validate_coordinates

_Source: TypeAlias = FilePath | Readable | ReadablePath
_Value = TypeVar("_Value", bound=GeoJSONValue)


def with_input_bounds(obj: _Value, data: Mapping[str, Any]) -> _Value:
    """Attach optional bounds to a freshly parsed object."""
    if "bbox" in data:
        obj._supplied_bounds = read_bounds(obj, data["bbox"])
    return obj


deserializer_args = """
    Parameters
    ----------

    defaultcrs
        Fallback CRS for incoming objects without a local or inherited CRS
        member. Defaults to longitude and latitude on the WGS84 ellipsoid.
    """

@docstring_insert(deserializer_args)
class Deserializer:
    """ Parse GeoJSON with deserializer.fromfile() or deserializer.fromstring().

    {}"""
    def __init__(self, defaultcrs: CRS | None = None) -> None:
        if defaultcrs is None:
            defaultcrs = DEFAULTCRS
        self.defaultcrs = defaultcrs
        return

    def __call__(self, f: _Source) -> GeoJSON:
        try:
            return self.fromstring(cast(str | bytes, f))
        except (TypeError, ValueError):
            return self.fromfile(f)

    def fromstring(self, s: str | bytes) -> GeoJSON:
        decoded = orjson.loads(s)
        # Custom deserializers may retain the decoded mapping.
        if type(self) is Deserializer and vars(self).keys() == {"defaultcrs"}:
            return _DecodedDeserializer(self.defaultcrs).deserialize(decoded)
        return self.deserialize(decoded)

    def fromfile(self, f: _Source) -> GeoJSON:
        if hasattr(f, 'read'):
            return self.fromstring(cast(Readable, f).read())
        if isinstance(f, (str, bytes, PathLike, int)):
            with open(f, "rb") as stream:
                return self.fromstring(stream.read())
        with cast(ReadablePath, f).open() as stream:
            return self.fromstring(stream.read())

    def _parsePoint(self, d: Mapping[str, Any], crs: CRS | None) -> Point:
        return Point(d["coordinates"], crs)

    def _parseMultiPoint(self, d: Mapping[str, Any], crs: CRS | None) -> MultiPoint:
        return MultiPoint(d["coordinates"], crs)

    def _parseLineString(self, d: Mapping[str, Any], crs: CRS | None) -> LineString:
        return LineString(d["coordinates"], crs)

    def _parseMultiLineString(self, d: Mapping[str, Any], crs: CRS | None) -> MultiLineString:
        return MultiLineString(d["coordinates"], crs)

    def _parsePolygon(self, d: Mapping[str, Any], crs: CRS | None) -> Polygon:
        coordinates = d["coordinates"]
        validate_coordinates("Polygon", coordinates, allow_open_rings=True)
        return Polygon(coordinates, crs)

    def _parseMultiPolygon(self, d: Mapping[str, Any], crs: CRS | None) -> MultiPolygon:
        coordinates = d["coordinates"]
        validate_coordinates("MultiPolygon", coordinates, allow_open_rings=True)
        return MultiPolygon(copy.deepcopy(coordinates), crs)

    def _parseGeometryCollection(self, o: Mapping[str, Any], crs: CRS | None) -> GeometryCollection:
        geoms = [cast(Geometry, self._deserialize(g, crs)) for g in o["geometries"]]
        return GeometryCollection(geoms, crs)

    def _parseFeature(self, o: Mapping[str, Any], crs: CRS | None) -> Feature:
        geometry = o["geometry"]
        geom = cast(Geometry, self._deserialize(geometry, crs)) if geometry is not None else None
        prop = o["properties"]
        fid = o.get("id", None)
        return with_input_bounds(Feature(geom, prop, fid, crs), o)

    def _parseFeatureCollection(self, o: Mapping[str, Any], crs: CRS | None) -> FeatureCollection:
        features = [self._parseFeature(f, f.get("crs", crs)) for f in o["features"]]
        return FeatureCollection(features, crs)

    def _deserialize(self, d: Mapping[str, Any], inherited_crs: CRS | None) -> GeoJSONValue:
        t = d["type"]
        crs = d.get("crs", inherited_crs)
        raw: GeoJSONValue
        if t == "FeatureCollection":
            raw = self._parseFeatureCollection(d, crs)
        elif t == "Feature":
            # Collection members also pass through _parseFeature directly.
            return self._parseFeature(d, crs)
        elif t == "Point":
            raw = self._parsePoint(d, crs)
        elif t == "MultiPoint":
            raw = self._parseMultiPoint(d, crs)
        elif t == "LineString":
            raw = self._parseLineString(d, crs)
        elif t == "MultiLineString":
            raw = self._parseMultiLineString(d, crs)
        elif t == "Polygon":
            raw = self._parsePolygon(d, crs)
        elif t == "MultiPolygon":
            raw = self._parseMultiPolygon(d, crs)
        elif t == "GeometryCollection":
            raw = self._parseGeometryCollection(d, crs)
        else:
            raise TypeError("Unrecognized type {0}".format(t))
        return with_input_bounds(raw, d)

    def deserialize(self, d: Mapping[str, Any]) -> GeoJSON:
        return GeoJSON(self._deserialize(d, self.defaultcrs))


class _DecodedDeserializer(Deserializer):
    def __init__(self, crs: CRS | None) -> None:
        self.defaultcrs = crs

    def _parsePolygon(self, d: Mapping[str, Any], crs: CRS | None) -> Polygon:
        return Polygon._from_decoded(d["coordinates"], crs)

    def _parseMultiPolygon(self, d: Mapping[str, Any], crs: CRS | None) -> MultiPolygon:
        return MultiPolygon._from_decoded(d["coordinates"], crs)


@docstring_insert(deserializer_args)
def fromdict(dct: Mapping[str, Any], *, defaultcrs: CRS | None = None) -> GeoJSON:
    """ Parse a GeoJSON mapping.
    {} """
    d = Deserializer(defaultcrs=defaultcrs)
    return d.deserialize(dct)

@docstring_insert(deserializer_args)
def fromfile(f: _Source, *, defaultcrs: CRS | None = None) -> GeoJSON:
    """ Read a GeoJSON file.
    {} """
    d = Deserializer(defaultcrs=defaultcrs)
    return d.fromfile(f)

@docstring_insert(deserializer_args)
def fromstring(s: str | bytes, *, defaultcrs: CRS | None = None) -> GeoJSON:
    """ Parse GeoJSON text.
    {} """
    d = Deserializer(defaultcrs=defaultcrs)
    return d.fromstring(s)
