# Implements antimeridian cutting
import itertools
from .types import (LineString, MultiLineString,
                    Polygon, MultiPolygon,
                    GeometryCollection,
                    Feature, FeatureCollection)

PRECISION = 1e-8

def _seg_crosses(x0, x1):
    return abs(x0-x1) > 180

def _split(pt0, pt1):
    # compute offset from antimeridian
    dx0 = float(abs((pt0[0] + 360) % 360 - 180))
    dx1 = float(abs((pt1[0] + 360) % 360 - 180))
    return round((dx1 * pt0[1] + dx0 * pt1[1]) / (dx0 + dx1), 8)

def _split_coordinate_string(coordinates):
    parts = []
    coords = [coordinates[0]]
    for i in range(len(coordinates)-1):
        pt0 = coordinates[i]
        pt1 = coordinates[i+1]
        if _seg_crosses(pt0[0], pt1[0]):
            ymerid = _split(pt0, pt1)
            if pt0[0]>0:
                # moving east
                coords.append((180, ymerid))
            else:
                coords.append((-180+PRECISION, ymerid))
            parts.append(coords)
            if pt0[0]>0:
                # moving east
                coords = [(-180+PRECISION, ymerid), pt1]
            else:
                coords = [(180, ymerid), pt1]
        else:
            coords.append(pt1)
    parts.append(coords)
    return parts

def _close_ring(coordinates):
    if coordinates[0] != coordinates[-1]:
        coordinates.append(coordinates[0])
    return coordinates

def _split_ring(ring):
    parts = _split_coordinate_string(ring)
    if len(parts) != 1 and parts[0][0] != 180:
        p = parts.pop()
        parts[0].extend(p)
    return [_close_ring(p) for p in parts]

def contains(poly0, poly1):
    """ Does poly0 contain poly1?
    As an initial implementation, returns True if any vertex of poly1 is within
    poly0.
    """
    # check for bounding box overlap
    bb0 = (min(p[0] for p in poly0), min(p[1] for p in poly0),
           max(p[0] for p in poly0), max(p[1] for p in poly0))
    bb1 = (min(p[0] for p in poly1), min(p[1] for p in poly1),
           max(p[0] for p in poly1), max(p[1] for p in poly1))
    if ((bb0[0] > bb1[2])
            or (bb0[2] < bb1[0])
            or (bb0[1] > bb1[3])
            or (bb0[3] < bb1[1])):
        return False

    # check each vertex
    def _isleft(p, p0, p1):
        return ((p1[0]-p0[0])*(p[1]-p0[1]) - (p[0]-p0[0])*(p1[1]-p0[1])) > 0

    for p in poly1:
        wn = 0
        for i in range(len(poly0)-1):
            p0 = poly0[i]
            p1 = poly0[i+1]
            if p0[1] <= p[1] < p1[1]:       # upward crossing
                if _isleft(p, p0, p1):
                    wn += 1
            elif p0[1] >= p[1] > p1[1]:
                if not _isleft(p, p0, p1):
                    wn -= 1
        if wn != 0:
            return True
    return False

def _crosses_antimeridian(coordinates):
    """ Determines whether a geometry or feature crosses the antimeridian by
    searching exhaustively.
    """
    for c0, c1 in zip(coordinates[:-1], coordinates[1:]):
        if _seg_crosses(c0[0], c1[0]):
            return True
    return False

def _seam_towards(seam, longitude):
    return -seam if _seg_crosses(seam, longitude) else seam

def _split_line(coordinates):
    """ Split a line with longitudes in [-180, 180] into continuous parts. """
    if not _crosses_antimeridian(coordinates) or any(abs(p[0]) > 180 for p in coordinates):
        return [coordinates]

    start = coordinates[0]
    part = [start]
    parts = []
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
        elif _seg_crosses(start[0], end[0]):
            seam = 180 if start[0] > 0 else -180
            to_seam = abs(seam - start[0])
            from_seam = abs(-seam - end[0])
            span = to_seam + from_seam
            crossing = tuple((from_seam * a + to_seam * b) / span
                             for a, b in zip(start[1:], end[1:]))
            part.append((seam, *crossing))
            parts.append(part)
            part = [(-seam, *crossing), end]
        else:
            part.append(end)
        start = end

    parts.append(part)
    return parts

def antimeridian_cut(obj):
    """ Given a multiple vertex GeoJSON object, *antimeridian_cut* splits the
    object wherever it crosses the antimeridian. If a split occurs, the return
    type is according to:

        given a             returns a
        ------------------  ------------------
        LineString          MultiLineString
        Polygon             MultiPolygon
        MultiLineString     MultiLineString
        MultiPolygon        MultiPolygon
        GeometryCollection  GeometryCollection
        Feature             Feature
        FeatureCollection   FeatureCollection

    A line that touches or follows the antimeridian may have its seam
    longitudes normalised without changing geometry type.
    """
    if isinstance(obj, LineString):
        parts = _split_line(obj.coordinates)
        if len(parts) > 1:
            return MultiLineString(parts, obj.crs)
        if parts[0] is not obj.coordinates:
            return LineString(parts[0], obj.crs)
        return obj
    elif isinstance(obj, Polygon):
        if _crosses_antimeridian(obj.coordinates[0]):
            outer_rings = _split_ring(obj.coordinates[0])
            if len(obj.coordinates) != 1:
                inner_rings = list(itertools.chain(*[_split_ring(hole)
                                    for hole in obj.coordinates[1:]]))
            else:
                inner_rings = []
            parts = []
            for ring in outer_rings:
                part = [ring]
                for hole in inner_rings:
                    if contains(ring, hole):
                        part.append(hole)
                parts.append(part)
            return MultiPolygon(parts, obj.crs)
        else:
            return obj
    elif isinstance(obj, MultiLineString):
        parts = [part for line in obj.coordinates for part in _split_line(line)]
        return MultiLineString(parts, obj.crs)
    elif isinstance(obj, MultiPolygon):
        parts = [antimeridian_cut(Polygon(c)) for c in obj.coordinates]
        return MultiPolygon([p.coordinates for p in parts], obj.crs)
    elif isinstance(obj, GeometryCollection):
        parts = [antimeridian_cut(geom) for geom in obj.geometries]
        return GeometryCollection(parts, obj.crs)
    elif isinstance(obj, Feature):
        return Feature(antimeridian_cut(obj.geometry), obj.properties,
                       obj.id, obj.crs)
    elif isinstance(obj, FeatureCollection):
        return FeatureCollection([antimeridian_cut(f) for f in obj.features],
                                 obj.crs)
    else:
        return obj
