import copy
from collections.abc import Mapping
from typing import Any, IO, TypeAlias, cast

import ujson

from .types import (Point, LineString, Polygon,
                    MultiPoint, MultiLineString, MultiPolygon,
                    GeometryCollection, Feature, FeatureCollection,
                    Geometry, GeoJSONValue)

from ._typing import CRS, FilePath, Readable, ReadablePath
from .crs import DEFAULTCRS

from .geojson import GeoJSON

from .docstrings import docstring_insert
from .validators import validate_coordinates

_Source: TypeAlias = FilePath | Readable | ReadablePath

deserializer_args = """
    Parameters
    ----------

    defaultcrs
        Default CRS member for incoming geometries. When inputs have no CRS
        member, this CRS is assumed. In accordance with RFC 7946, this is taken
        to be longitude and latitude on the WGS84 ellipsoid, however this
        behaviour may be altered by assigning to the DEFAULTCRS module
        variable.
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
        # ujson accepts both forms, including when the caller has a union type.
        return self.deserialize(ujson.loads(cast(str, s)))

    def fromfile(self, f: _Source) -> GeoJSON:
        if hasattr(f, 'read'):
            return self.deserialize(ujson.load(cast(IO[Any], f)))
        elif hasattr(f, 'open'):
            with cast(ReadablePath, f).open() as stream:
                return self.deserialize(ujson.load(cast(IO[Any], stream)))
        with open(cast(FilePath, f)) as stream:
            return self.deserialize(ujson.load(stream))

    def _parsePoint(self, d: Mapping[str, Any]) -> Point:
        crs = d.get("crs", self.defaultcrs)
        return Point(d["coordinates"], crs)

    def _parseMultiPoint(self, d: Mapping[str, Any]) -> MultiPoint:
        crs = d.get("crs", self.defaultcrs)
        return MultiPoint(d["coordinates"], crs)

    def _parseLineString(self, d: Mapping[str, Any]) -> LineString:
        crs = d.get("crs", self.defaultcrs)
        return LineString(d["coordinates"], crs)

    def _parseMultiLineString(self, d: Mapping[str, Any]) -> MultiLineString:
        crs = d.get("crs", self.defaultcrs)
        return MultiLineString(d["coordinates"], crs)

    def _parsePolygon(self, d: Mapping[str, Any]) -> Polygon:
        crs = d.get("crs", self.defaultcrs)
        coordinates = d["coordinates"]
        validate_coordinates("Polygon", coordinates, allow_open_rings=True)
        coords = copy.copy(coordinates)
        for i, ring in enumerate(coords):
            if ring[0] != ring[-1]:
                ring.append(ring[0])
        return Polygon(coords, crs)

    def _parseMultiPolygon(self, d: Mapping[str, Any]) -> MultiPolygon:
        crs = d.get("crs", self.defaultcrs)
        coordinates = d["coordinates"]
        validate_coordinates("MultiPolygon", coordinates, allow_open_rings=True)
        coords = copy.deepcopy(coordinates)
        for j, polygon in enumerate(coords):
            for i, ring in enumerate(polygon):
                if ring[0] != ring[-1]:
                    ring.append(ring[0])
        return MultiPolygon(coords, crs)

    def _parseGeometryCollection(self, o: Mapping[str, Any]) -> GeometryCollection:
        crs = o.get("crs", self.defaultcrs)
        geoms = [cast(Geometry, self._deserialize(g)) for g in o["geometries"]]
        return GeometryCollection(geoms, crs)

    def _parseFeature(self, o: Mapping[str, Any]) -> Feature:
        crs = o.get("crs", self.defaultcrs)
        geometry = o["geometry"]
        geom = cast(Geometry, self._deserialize(geometry)) if geometry is not None else None
        prop = o["properties"]
        fid = o.get("id", None)
        return Feature(geom, prop, fid, crs)

    def _parseFeatureCollection(self, o: Mapping[str, Any]) -> FeatureCollection:
        crs = o.get("crs", self.defaultcrs)
        features = [self._parseFeature(f) for f in o["features"]]
        return FeatureCollection(features, crs)

    def _deserialize(self, d: Mapping[str, Any]) -> GeoJSONValue:
        t = d["type"]
        raw: GeoJSONValue
        if t == "FeatureCollection":
            raw = self._parseFeatureCollection(d)
        elif t == "Feature":
            raw = self._parseFeature(d)
        elif t == "Point":
            raw = self._parsePoint(d)
        elif t == "MultiPoint":
            raw = self._parseMultiPoint(d)
        elif t == "LineString":
            raw = self._parseLineString(d)
        elif t == "MultiLineString":
            raw = self._parseMultiLineString(d)
        elif t == "Polygon":
            raw = self._parsePolygon(d)
        elif t == "MultiPolygon":
            raw = self._parseMultiPolygon(d)
        elif t == "GeometryCollection":
            raw = self._parseGeometryCollection(d)
        else:
            raise TypeError("Unrecognized type {0}".format(t))
        return raw

    def deserialize(self, d: Mapping[str, Any]) -> GeoJSON:
        return GeoJSON(self._deserialize(d))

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
