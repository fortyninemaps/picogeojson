import ujson

from .types import GeometryCollection, Feature, FeatureCollection

from .antimeridian import antimeridian_cut, _split_line
from .bbox import geojson_bbox

from .funcs import identity

from .docstrings import docstring_insert

serializer_args = """
    Parameters
    ----------
    antimeridian_cutting : bool
        Indicates whether geometries spanning the dateline should be split,
        possibly changing type in the process (e.g. LineString to
        MultiLineString) (default True). A polygon that winds around a pole or
        has an ambiguous cut raises ValueError when cutting is enabled.

    write_bbox : bool
        Attempt to write a `bbox` member (default True).

    write_crs : bool
        Causes geometries and features to have a `crs` member (default False).

    precision : int
        If set, restricts the precision after the decimal in the output
    """

@docstring_insert(serializer_args)
class Serializer(object):
    """ Class for converting GeoJSON named tuples to GeoJSON.

    Usage:

        serializer = GeoJSONSerializer(antimeridian_cutting=True)
        json_string = serializer(named_tuple)

    {}"""
    def __init__(self, antimeridian_cutting: bool=True, write_bbox: bool=True, write_crs: bool=False, precision: int=None):
        self.antimeridian_cutting = antimeridian_cutting
        self.write_bbox = write_bbox
        self.write_crs = write_crs
        if precision is None:
            self.prepare_coords = identity
        else:
            self.prepare_coords = lambda cx: fixed_precision(cx, precision)
        return

    def __call__(self, geom):
        return ujson.dumps(self.geojson_asdict(geom), indent=0)

    def geojson_asdict(self, geom, root=True):
        if isinstance(geom, Feature):
            return self.feature_asdict(geom)
        if isinstance(geom, GeometryCollection):
            return self.geometry_collection_asdict(geom)
        if isinstance(geom, FeatureCollection):
            return self.feature_collection_asdict(geom)

        geometry_type = type(geom).__name__
        if self.antimeridian_cutting and geometry_type == "LineString":
            parts = self._prepare_line_parts(geom.coordinates)
            if len(parts) == 1:
                coordinates = parts[0]
            else:
                geometry_type = "MultiLineString"
                coordinates = parts
        elif self.antimeridian_cutting and geometry_type == "MultiLineString":
            coordinates = [part for line in geom.coordinates
                           for part in self._prepare_line_parts(line)]
        else:
            if self.antimeridian_cutting and geometry_type in ("Polygon", "MultiPolygon"):
                geom = antimeridian_cut(geom)
                geometry_type = type(geom).__name__
            coordinates = self.prepare_coords(geom.coordinates)

        d = {"type": geometry_type, "coordinates": coordinates}
        self._add_bbox(d, root)
        if root and self.write_crs and (geom.crs is not None):
            d["crs"] = geom.crs
        return d

    def _prepare_line_parts(self, coordinates):
        parts = [self.prepare_coords(part) for part in _split_line(coordinates)]
        if len(parts) == 1 or self.prepare_coords is identity:
            return parts

        # Rounding can collapse a short fragment at the seam.
        noncollapsed = [part for part in parts if any(p != part[0] for p in part[1:])]
        # Keep one fragment if the whole source line rounds to a single point.
        return noncollapsed or parts[:1]

    def _add_bbox(self, data, root):
        if root and self.write_bbox:
            bb = geojson_bbox(data)
            if bb is not None:
                data["bbox"] = bb

    def feature_asdict(self, feature: Feature, root: bool=True):
        d = {"type": "Feature",
             "geometry": self.geojson_asdict(feature.geometry, root=False),
             "properties": feature.properties}

        if feature.id is not None:
            d["id"] = feature.id

        self._add_bbox(d, root)
        if root and self.write_crs and (feature.crs is not None):
            d["crs"] = feature.crs
        return d

    def geometry_collection_asdict(self, coll, root=True):
        d = {"type": "GeometryCollection",
             "geometries": [self.geojson_asdict(g, root=False)
                            for g in coll.geometries]}

        self._add_bbox(d, root)
        if root and self.write_crs and (coll.crs is not None):
            d["crs"] = coll.crs
        return d

    def feature_collection_asdict(self, coll, root=True):
        d = {"type": "FeatureCollection",
             "features": [self.feature_asdict(f, root=False) for f in coll.features]}

        self._add_bbox(d, root=True)
        if root and self.write_crs and (coll.crs is not None):
            d["crs"] = coll.crs
        return d

@docstring_insert(serializer_args)
def todict(geom, **kw) -> dict:
    """ Serialize *geom* to a dictionary.
    {} """
    s = Serializer(**kw)
    return s.geojson_asdict(geom)

@docstring_insert(serializer_args)
def tostring(geom, **kw) -> str:
    """ Serialize *geom* to a JSON string.
    {} """
    s = Serializer(**kw)
    return s(geom)

@docstring_insert(serializer_args)
def tofile(geom, f, **kw) -> None:
    """ Serialize *geom* to a file.
    {} """
    data = tostring(geom, **kw)
    if hasattr(f, "write"):
        f.write(data)
    elif hasattr(f, "open"):
        with f.open("w") as fobj:
            fobj.write(data)
    else:
        with open(f, "w") as fobj:
            fobj.write(data)

def fixed_precision(A, prec=6):
    """ Recursively convert nested iterables or coordinates to nested lists at
    fixed precision. """
    if hasattr(A, '__iter__'):
        return [fixed_precision(el, prec=prec) for el in A]
    else:
        return round(A, prec)

