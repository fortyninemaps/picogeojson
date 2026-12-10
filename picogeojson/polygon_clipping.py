""" Planar clipping of unwrapped polygon rings against longitude strips. """

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Sequence
from decimal import Decimal
from fractions import Fraction
from functools import cache
from itertools import islice, pairwise
from math import ceil, floor
from numbers import Rational
from operator import itemgetter
from typing import TypeAlias

from ._typing import LineCoordinates, PolygonCoordinates, Position
from .clipping_precision import certify_conversion, node_seam_contacts, seam_latitudes
from .clipping_topology import VertexIndex, node_contacts


_Position: TypeAlias = tuple[Fraction, ...]
_XY: TypeAlias = tuple[Fraction, Fraction]
_Edge: TypeAlias = tuple[_XY, _XY]
_Ring: TypeAlias = list[_Position]
_Polygon: TypeAlias = list[_Ring]
_Segment: TypeAlias = tuple[_Position, _Position]
_longitude: Callable[[Position], float] = itemgetter(0)
_JSON_INT_MIN = -(1 << 63)
_JSON_INT_MAX = (1 << 64) - 1


def clip_polygon(coordinates: PolygonCoordinates) -> list[PolygonCoordinates]:
    """ Cut normalised longitude/latitude rings at the antimeridian. """
    source, exact, unstable = prepare_polygon(coordinates)
    if exact is None:
        return [source]
    result = _wrap_polygons(exact, 0, _output_number_converter(source),
                            pinned=_seam_pins(source, exact))
    if unstable or _has_high_precision_xy(source):
        return _check_encoded_boundaries(exact, result, unstable)
    return result


def prepare_polygon(coordinates: PolygonCoordinates) -> tuple[PolygonCoordinates, list[_Polygon] | None, bool]:
    """Return the source, any exact cut parts, and whether encoding destabilises a half turn."""
    frame = frame_latitudes(coordinates[0])
    if frame is not None:
        refined = _subdivide_frame(coordinates[0])
        if refined is not coordinates[0]:
            coordinates = [refined, *coordinates[1:]]
    crosses, unstable = False, False
    for ring in coordinates:
        if _spans_hemispheres(ring):
            for a, b in pairwise(ring):
                x, u = a[0], b[0]
                if _crosses_seam(x, u):
                    crosses = True
                elif ((type(x) not in (int, float) or type(u) not in (int, float))
                      and -180 <= x <= 180 and -180 <= u <= 180 and _crosses_seam(float(x), float(u))):
                    unstable = True
    if ((not crosses and not unstable
         and not any(frame_latitudes(hole) is not None or
                     (frame is not None and any(p[0] in (-180, 180) or p[1] in frame for p in hole))
                     for hole in coordinates[1:]))
            or any(not -180 <= p[0] <= 180 for ring in coordinates for p in ring)):
        return coordinates, None, False

    shell, pole = _unwrap(coordinates[0], exterior=True)
    rings = [(shell, True)] if frame is None else []
    # A full-width frame begins filled between its two parallels. A winding
    # shell begins filled at its selected pole. Contractible shells contribute
    # their closed boundary directly, regardless of their lifted width.
    parallels = ({Fraction(frame[0]): -1, Fraction(frame[1]): 1} if frame is not None
                 else {Fraction(pole * 90): pole} if pole else {})
    for hole_coordinates in coordinates[1:]:
        hole_frame = frame_latitudes(hole_coordinates)
        if hole_frame is not None:
            hole_coordinates = _subdivide_frame(hole_coordinates)
        hole, hole_pole = _unwrap(hole_coordinates, exterior=False)
        if frame is not None and any(not frame[0] <= p[1] <= frame[1] for p in hole):
            raise ValueError("polygon hole lies outside its full-width frame")
        if hole_pole:
            latitude = Fraction(hole_pole * 90)
            if parallels.get(latitude) != hole_pole:
                raise ValueError("a pole-winding hole requires a shell enclosing that pole")
            del parallels[latitude]
        rings.append((hole, hole_frame is None))

    segments = ((owner, a, b) for owner, (ring, periodic) in enumerate(rings)
                for a, b in (_periodic_segments(ring) if periodic else pairwise(ring)))
    polygons = _clip_strip(segments, -180, 180, parallels=parallels,
                           frame=shell if frame is not None else None,
                           multiple_rings=len(coordinates) > 1)
    if not polygons:
        raise ValueError("antimeridian cutting produced no polygon area")
    return coordinates, polygons, unstable


def frame_latitudes(ring: LineCoordinates) -> tuple[float, float] | None:
    """Recognise one literal traversal of a rectangle spanning both seam sides."""
    first = ring[0]
    if ((first[0] not in (-180, 180) and first[1] != ring[1][1])
            or first[0] != ring[-1][0] or first[1] != ring[-1][1]):
        return None
    horizontal: dict[bool, float] = {}
    counterclockwise = None
    circuits = 0
    for a, b in pairwise(ring):
        x, y = a[0], a[1]
        u, v = b[0], b[1]
        if not (-180 <= u <= 180 and -90 <= v <= 90):
            return None
        if x == u and y == v:
            continue
        if y == v:
            eastward = u > x
            if horizontal.setdefault(eastward, y) != y:
                return None
            if x <= 0 < u:
                circuits += 1
        elif x == u and x in (-180, 180):
            forward = (v > y) == (x == 180)
            if counterclockwise is not None and counterclockwise != forward:
                return None
            counterclockwise = forward
        else:
            return None
    if (circuits != 1 or len(horizontal) != 2 or horizontal[True] == horizontal[False]
            or counterclockwise != (horizontal[True] < horizontal[False])):
        return None
    return min(horizontal.values()), max(horizontal.values())


def _is_world_frame(ring: LineCoordinates) -> bool:
    return frame_latitudes(ring) == (-90, 90)


def _subdivide_frame(ring: LineCoordinates) -> LineCoordinates:
    refined: list[Position] = [ring[0]]
    as_number = _output_number_converter((ring,))
    for a, b in pairwise(ring):
        if a[1] == b[1] and abs(Fraction(a[0]) - Fraction(b[0])) >= 180:
            start, end = tuple(map(Fraction, a)), tuple(map(Fraction, b))
            west, east = sorted((start[0], end[0]))
            for longitude in ((-60, 60) if start[0] < end[0] else (60, -60)):
                if west < longitude < east:
                    point = _at_longitude(start, end, longitude)
                    refined.append(tuple(v if v == w else as_number(n)
                                         for v, w, n in zip(a, b, point)))
        refined.append(b)
    return refined if len(refined) != len(ring) else ring


def _has_high_precision_xy(polygon: PolygonCoordinates) -> bool:
    return any(type(p[0]) not in (int, float) or type(p[1]) not in (int, float)
               for ring in polygon for p in ring)


def _check_encoded_boundaries(exact: list[_Polygon], output: list[PolygonCoordinates],
                              unstable: bool) -> list[PolygonCoordinates]:
    """Verify high-precision vertices survive encoding and stabilise literal half turns."""
    native: list[_Polygon] = [[[(Fraction(float(p[0])), Fraction(float(p[1])),
                                 *map(Fraction, islice(p, 2, None)))
                                for p in ring] for ring in polygon] for polygon in output]
    certify_conversion(exact, native)
    if not unstable:
        return output

    # Any unstable literal half turn crosses Greenwich. Subdivide every edge
    # there so the latitude solver sees all neighbouring crossings and contacts.
    authored = {p[1] for polygon in native for ring in polygon for p in ring if p[0] == 0}
    for polygon in native:
        for i, ring in enumerate(polygon):
            refined = [ring[0]]
            for a, b in pairwise(ring):
                if min(a[0], b[0]) < 0 < max(a[0], b[0]):
                    refined.append(_at_longitude(a, b, 0))
                refined.append(b)
            polygon[i] = refined
    vertices = VertexIndex((p[0], p[1]) for poly in native for ring in poly for p in ring if p[0] != 0)
    for polygon in native:
        polygon[:] = [node_seam_contacts(ring, vertices, (0,)) for ring in polygon]
    latitudes = seam_latitudes(native, 0, vertices, meridians=(0,), pinned=authored)
    result: list[PolygonCoordinates] = []
    for polygon, source in zip(native, output):
        if latitudes:
            for ring in polygon:
                for i, p in enumerate(ring):
                    if p[0] == 0 and p[1] in latitudes:
                        ring[i] = (p[0], Fraction(latitudes[p[1]]), *p[2:])
        result.extend(_wrap_polygons([polygon], 0, _output_number_converter(source), {}))
    return result


def _crosses_seam(a: float, b: float) -> bool:
    try:
        delta: float | Fraction = abs(a - b)
        if delta != 180 and not isinstance(delta, Decimal):
            return delta > 180
    except (TypeError, ArithmeticError):
        pass
    # Floats can round to 180, and Decimal subtraction uses the active context.
    return abs(Fraction(a) - Fraction(b)) > 180


def _spans_hemispheres(ring: LineCoordinates) -> bool:
    # A short edge between normalised longitudes in one hemisphere cannot
    # cross the seam. Check the common case without a Python loop over edges.
    if ring[0][0] >= 0:
        return min(map(_longitude, ring)) < 0
    return max(map(_longitude, ring)) > 0


def _longitude_winding(ring: LineCoordinates) -> int:
    return longitude_coverage(ring)[0]


def longitude_coverage(ring: LineCoordinates) -> tuple[int, bool]:
    """Return signed longitude winding and whether the lift spans at least 360°."""
    if not _spans_hemispheres(ring):
        return 0, False
    if frame_latitudes(ring) is not None:
        return 0, True

    turns = 0
    # Compare (turn, longitude) pairs directly. The order agrees with lifted
    # longitude, including equivalent 180/-180 strip endpoints.
    west = east = (0, ring[0][0])
    for a, b in pairwise(ring):
        if _crosses_seam(a[0], b[0]):
            turns += 1 if b[0] < a[0] else -1
        current = (turns, b[0])
        if current < west:
            west = current
        if current > east:
            east = current
    strips = east[0] - west[0]
    full = (strips > 1 or (strips == 1 and east[1] >= west[1])
            or (strips == 0 and west[1] == -180 and east[1] == 180))
    if (turns or full) and any(not (-180 <= p[0] <= 180 and -90 <= p[1] <= 90) for p in ring):
        return 0, False
    return turns, full


def _shift(point: _Position, longitude_offset: int) -> _Position:
    return (point[0] + longitude_offset, *point[1:])


def _join_position(a: _Position, b: _Position) -> _Position:
    """Keep all supplied ordinates at one horizontal position."""
    longer, shorter = (a, b) if len(a) >= len(b) else (b, a)
    if longer[:len(shorter)] != shorter:
        raise ValueError("conflicting polygon ordinates at a shared vertex")
    return longer


def _unwrap(coordinates: LineCoordinates, exterior: bool) -> tuple[_Ring, int]:
    # Exact predicates keep coincident crossings and very short edges distinct
    # while building the topology. Convert back to JSON numbers at the end.
    points = (tuple(map(Fraction, position)) for position in coordinates)
    first = next(points)
    previous = first
    ring: _Ring = [first]
    offset = 0
    for point in points:
        delta = point[0] - previous[0]
        # At an exact half turn retain the signed literal delta. Reversing a
        # ring consequently reverses this edge on the same meridians.
        if delta > 180:
            offset -= 360
        elif delta < -180:
            offset += 360
        position = _shift(point, offset)
        if position != ring[-1]:
            if position[:2] == ring[-1][:2]:
                ring[-1] = _join_position(ring[-1], position)
            else:
                ring.append(position)
        previous = point

    last = _shift(ring[-1], -offset)
    if ring[0] != last and ring[0][:2] == last[:2]:
        ring[0] = _join_position(ring[0], last)
        ring[-1] = _shift(ring[0], offset)
    if offset:
        if abs(offset) != 360:
            raise ValueError("cannot cut a polygon ring that winds more than once around a pole")
        if any(not -90 <= point[1] <= 90 for point in ring):
            raise ValueError("a winding ring requires geographic latitude coordinates")
        if len(ring) < 4:
            raise ValueError("cannot cut a polygon with a degenerate ring")
        # The exterior has filled area on its left. A hole encloses the
        # opposite side of its own directed boundary.
        return ring, (offset if exterior else -offset) // 360
    area = _signed_area_twice(ring)
    if len(ring) < 4 or ring[0] != ring[-1] or area == 0:
        raise ValueError("cannot cut a polygon with a degenerate ring")
    return (ring if (area > 0) == exterior else ring[::-1]), 0


def _periodic_segments(ring: _Ring) -> Iterator[_Segment]:
    # Project each edge into the canonical strip. A short edge meets at most
    # two copies of the strip, even when its ring backtracks across the seam.
    for a, b in pairwise(ring):
        west, east = sorted((a[0], b[0]))
        first = ceil((west - 180) / 360)
        last = floor((east + 180) / 360)
        for turn in range(first, last + 1):
            yield _shift(a, -360 * turn), _shift(b, -360 * turn)

def _signed_area_twice(ring: Sequence[_Position]) -> Fraction | int:
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:]))


def _point_location(point: _Position, ring: Sequence[_Position]) -> int:
    """ Return 1 inside, -1 outside, and 0 on the boundary. """
    x, y = point[:2]
    inside = False
    for a, b in zip(ring, ring[1:]):
        cross = (b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])
        if (cross == 0 and min(a[0], b[0]) <= x <= max(a[0], b[0])
                and min(a[1], b[1]) <= y <= max(a[1], b[1])):
            return 0
        if (a[1] > y) != (b[1] > y) and (cross > 0) == (b[1] > a[1]):
            inside = not inside
    return 1 if inside else -1


def _contains_ring(shell: Sequence[_Position], hole: Sequence[_Position]) -> bool:
    # A hole can touch its shell at an isolated vertex.
    for point in hole[:-1]:
        location = _point_location(point, shell)
        if location != 0:
            return location == 1
    return False


def _at_longitude(a: _Position, b: _Position, longitude: int) -> _Position:
    fraction = (longitude - a[0]) / (b[0] - a[0])
    return (Fraction(longitude), *(start + (end - start) * fraction
                                   for start, end in zip(a[1:], b[1:])))


def _position_at_node(a: _Position, b: _Position, xy: _XY) -> _Position:
    axis = 0 if a[0] != b[0] else 1
    fraction = (xy[axis] - a[axis]) / (b[axis] - a[axis])
    return (*xy, *(start + (end - start) * fraction for start, end in zip(a[2:], b[2:])))


def _clip_strip(segments: Iterable[tuple[int, _Position, _Position]], west: int, east: int, *,
                parallels: dict[Fraction, int], frame: _Ring | None,
                multiple_rings: bool) -> list[_Polygon]:
    upward_seams: dict[int | Fraction, bool] = {west: False, east: True}
    positions: dict[_XY, _Position] = {}
    edges: list[_Edge] = []
    balance: Counter[_XY] = Counter()
    sides = {Fraction(-90): -1, Fraction(90): 1, **parallels}
    events: Counter[_XY] = Counter()
    source_rings: dict[_Edge, int] = {}
    elevated_edges: dict[_Edge, _Segment] = {}
    elevated_sides: list[tuple[_Position, _Position, bool]] = []

    def remember(point: _Position) -> _XY:
        xy = (point[0], point[1])
        previous = positions.setdefault(xy, point)
        if previous != point:
            positions[xy] = _join_position(previous, point)
        return xy

    for owner, a, b in segments:
        if max(a[0], b[0]) < west or min(a[0], b[0]) > east:
            continue
        if a[0] == b[0] and a[0] in upward_seams:
            # Rebuild seam edges from the winding imbalance. Retain the
            # original vertices of edges with area on the strip side.
            if (b[1] > a[1]) == upward_seams[a[0]]:
                remember(a)
                remember(b)
                if len(a) > 2 and len(b) > 2:
                    elevated_sides.append((a, b, False))
            continue
        clipped_start = (a if west <= a[0] <= east
                         else _at_longitude(a, b, west if a[0] < west else east))
        clipped_end = (b if west <= b[0] <= east
                       else _at_longitude(a, b, west if b[0] < west else east))
        if clipped_start[:2] == clipped_end[:2]:
            continue
        start, end = remember(clipped_start), remember(clipped_end)
        if start[1] == end[1] and start[1] in sides:
            left, right = sorted((start, end))
            side = sides[start[1]]
            direction = side if start == right else -side
            events[left] += direction
            events[right] -= direction
            if len(clipped_start) > 2 and len(clipped_end) > 2:
                elevated_sides.append((clipped_start, clipped_end, False))
        else:
            edges.append((start, end))
            balance[start] -= 1
            balance[end] += 1
            if multiple_rings:
                source_rings[start, end] = owner
                if len(clipped_start) > 2 and len(clipped_end) > 2:
                    elevated_edges[start, end] = (clipped_start, clipped_end)

    if frame is not None:
        # The frame is already cut. Keep its vertices on surviving intervals.
        # A hole endpoint supplies the ordinates where a notch meets the frame.
        for point in frame:
            xy = (point[0], point[1])
            existing = positions.setdefault(xy, point)
            if len(existing) < len(point) and point[:len(existing)] == existing:
                positions[xy] = point
        elevated_sides.extend((a, b, True) for a, b in pairwise(frame)
                              if len(a) > 2 and len(b) > 2 and a[:2] != b[:2])

    for latitude, side in sides.items():
        # The baseline for a cap or literal parallel is one. Source edges
        # touching it may subtract it along part of its length. At the other
        # pole the baseline is zero and source edges may add filled intervals.
        if latitude in parallels:
            if frame is None:
                for lon in (west, -60, 60, east):
                    corner = (Fraction(lon), latitude)
                    positions.setdefault(corner, corner)
            events[(Fraction(west), latitude)] += 1
            events[(Fraction(east), latitude)] -= 1
        flow = 0
        for left, right in pairwise(sorted(xy for xy in positions if xy[1] == latitude)):
            flow += events[left]
            if flow == 1:
                start, end = (right, left) if side > 0 else (left, right)
                edges.append((start, end))
                balance[start] -= 1
                balance[end] += 1
            elif flow != 0:
                raise ValueError("ambiguous polygon boundary along a limiting parallel")

    for seam, upward in upward_seams.items():
        vertices = sorted((xy for xy in positions if xy[0] == seam), reverse=not upward)
        flow = 0
        for start, end in zip(vertices, vertices[1:]):
            # All boundaries keep filled area on the left. At a seam, one
            # unmatched incoming edge opens a filled interval in that direction.
            flow += balance[start]
            if flow == 1:
                edges.append((start, end))
            elif flow != 0:
                raise ValueError("ambiguous polygon boundary along the antimeridian")
        if vertices and flow + balance[vertices[-1]] != 0:
            raise ValueError("unclosed polygon boundary along the antimeridian")

    shells: list[list[list[_XY]]] = []
    holes: list[list[_XY]] = []
    if elevated_sides:
        # Boundary sweeps have already split the seam and limiting parallels.
        # Recover source heights only at vertices of intervals that survived.
        index = VertexIndex(a for a, _ in edges)
        for a, b, is_frame in elevated_sides:
            xmin, xmax = sorted((a[0], b[0]))
            ymin, ymax = sorted((a[1], b[1]))
            for xy in index.query(xmin, ymin, xmax, ymax):
                if xy == a[:2] or xy == b[:2]:
                    continue
                node = _position_at_node(a, b, xy)
                if not is_frame or node[:len(positions[xy])] == positions[xy]:
                    remember(node)

    def interpolate_contact(edge: _Edge, xy: _XY) -> None:
        if edge in elevated_edges:
            a, b = elevated_edges[edge]
            remember(_position_at_node(a, b, xy))

    if multiple_rings:
        edges = node_contacts(edges, source_rings, interpolate_contact if elevated_edges else None)
    for boundary in _trace_rings(edges):
        area = _signed_area_twice(boundary)
        if area > 0:
            shells.append([boundary])
        elif area < 0:
            holes.append(boundary)
        else:
            raise ValueError("antimeridian cutting produced a degenerate ring")
    if holes:
        # Only shells reaching a hole's latitude can contain it. The ordering
        # start, query, end includes point contacts on a limiting latitude.
        opening, query, closing = range(3)
        latitude_events = [(min(p[1] for p in shell), opening, i) for i, (shell,) in enumerate(shells)]
        latitude_events.extend((hole[0][1], query, i) for i, hole in enumerate(holes))
        latitude_events.extend((max(p[1] for p in shell), closing, i) for i, (shell,) in enumerate(shells))
        active: set[int] = set()
        owner = [0] * len(holes)
        for _, event, i in sorted(latitude_events):
            if event == opening:
                active.add(i)
            elif event == closing:
                active.remove(i)
            else:
                owners = [j for j in active if _contains_ring(shells[j][0], holes[i])]
                if len(owners) != 1:
                    raise ValueError("cannot assign a clipped polygon hole to a shell")
                owner[i] = owners[0]
        for i, hole in zip(owner, holes):
            shells[i].append(hole)
    return [[[positions[xy] for xy in ring] for ring in polygon] for polygon in shells]


def _clockwise_turn(start: _XY, vertex: _XY, end: _XY) -> tuple[int, Fraction | int]:
    """ Order outgoing rays clockwise from the reversed incoming ray. """
    ax, ay = start[0] - vertex[0], start[1] - vertex[1]
    bx, by = end[0] - vertex[0], end[1] - vertex[1]
    cross = ay * bx - ax * by
    dot = ax * bx + ay * by
    if cross == 0:
        return (0 if dot > 0 else 2, 0)
    return (1 if cross > 0 else 3, -dot / cross)


def _trace_rings(edges: Sequence[_Edge]) -> Iterator[list[_XY]]:
    outgoing: defaultdict[_XY, list[int]] = defaultdict(list)
    for index, (start, _) in enumerate(edges):
        outgoing[start].append(index)

    successors = []
    for start, end in edges:
        candidates = outgoing[end]
        if not candidates:
            raise ValueError("unclosed polygon boundary after antimeridian cutting")
        if len(candidates) == 1:
            successors.append(candidates[0])
        else:
            successors.append(min(candidates,
                                  key=lambda i: _clockwise_turn(start, end, edges[i][1])))
    if len(set(successors)) != len(edges):
        raise ValueError("ambiguous polygon boundary after antimeridian cutting")

    visited = set()
    for index, (start, _) in enumerate(edges):
        if index in visited:
            continue
        path = [start]
        indices = {start: 0}
        while index not in visited:
            visited.add(index)
            end = edges[index][1]
            if end in indices:
                # A point contact can make a boundary walk visit the shell
                # and a touching hole. Emit a separate ring for each loop.
                first = indices[end]
                yield path[first:] + [end]
                for point in path[first + 1:]:
                    del indices[point]
                del path[first + 1:]
            else:
                indices[end] = len(path)
                path.append(end)
            index = successors[index]


def _output_number_converter(source: PolygonCoordinates) -> Callable[[Fraction], float]:
    @cache
    def wide_number_type() -> type[float]:
        representation: type[float] = float
        ordinates = (v for ring in source for point in ring for v in islice(point, 2, None))
        for v in ordinates:
            if _JSON_INT_MIN <= v <= _JSON_INT_MAX:
                continue
            if isinstance(v, Rational) and v.denominator == 1:
                return int
            if isinstance(v, Decimal):
                representation = type(v)
        return representation

    def as_number(value: Fraction) -> float:
        if value.denominator == 1:
            n = value.numerator
            # Large finite floats can also be whole numbers. Preserve explicit
            # integer ordinates, but avoid manufacturing an unencodable integer.
            if _JSON_INT_MIN <= n <= _JSON_INT_MAX:
                return n
            return wide_number_type()(n)
        return float(value)

    return as_number


def _seam_pins(source: PolygonCoordinates, exact: Sequence[_Polygon] | None) -> Iterator[Fraction]:
    """Find authored seam latitudes retained by this member after cutting."""
    authored = {Fraction(p[1]) for ring in source for p in ring if p[0] in (-180, 180)}
    if exact is None:
        yield from authored
    elif authored:
        yield from (p[1] for polygon in exact for ring in polygon for p in ring
                    if p[0] in (-180, 180) and p[1] in authored)


def _wrap_polygons(polygons: Sequence[_Polygon], offset: int,
                   as_number: Callable[[Fraction], float],
                   seam_overrides: dict[Fraction, float] | None = None, *,
                   pinned: Iterable[Fraction] | None = None) -> list[PolygonCoordinates]:
    exact_vertices: dict[tuple[float, ...], _Position] = {}
    latitudes = seam_latitudes(polygons, offset, pinned=pinned) if seam_overrides is None else seam_overrides

    def wrap(point: _Position) -> tuple[float, ...]:
        result = tuple(map(as_number, _shift(point, -offset)))
        x, y = result[:2]
        if latitudes and point[0] in (offset - 180, offset + 180) and point[1] in latitudes:
            y = latitudes[point[1]]
            result = (x, y, *result[2:])
        if (x in (-180, 180) and point[0] != x + offset) or (y in (-90, 90) and point[1] != y):
            raise ValueError("polygon vertex rounds onto the seam or a pole at floating-point precision")
        if exact_vertices.setdefault(result[:2], point[:2]) != point[:2]:
            raise ValueError("distinct polygon vertices collapse at floating-point precision")
        return result

    return [[[wrap(point) for point in ring] for ring in polygon] for polygon in polygons]


def clip_polygons(coordinates: Sequence[PolygonCoordinates]) -> list[PolygonCoordinates]:
    """Cut each member and round shared seam latitudes consistently across members."""
    if len(coordinates) == 1:
        return clip_polygon(coordinates[0])
    prepared = [prepare_polygon(member) for member in coordinates]
    cut_parts = [part for _, parts, _ in prepared if parts is not None for part in parts]
    if not cut_parts:
        return [source for source, _, _ in prepared]

    # A wholly uncut neighbour can still pin a seam latitude or touch an edge
    # of a cut member. Only build its exact coordinates if an event must move.
    unstable = any(half_turn for _, _, half_turn in prepared)
    check = unstable or any(_has_high_precision_xy(source) for source, _, _ in prepared)
    moving = any(abs(p[0]) == 180 and p[1] != float(p[1])
                 for part in cut_parts for ring in part for p in ring)
    fixed = {i: [[tuple(map(Fraction, p)) for p in ring] for ring in source]
             for i, (source, parts, _) in enumerate(prepared) if parts is None and (moving or check)}
    affected = set()
    if moving:
        all_parts = [*cut_parts, *fixed.values()]
        vertices = VertexIndex((p[0], p[1]) for part in all_parts for ring in part
                               for p in ring if abs(p[0]) != 180)
        affected = {i for i, part in fixed.items() if any(abs(p[0]) == 180 and p[1] != float(p[1])
                                                           for ring in part for p in ring)}
        for part in (*cut_parts, *(fixed[i] for i in affected)):
            part[:] = [node_seam_contacts(ring, vertices) for ring in part]
        pins = (y for source, parts, _ in prepared for y in _seam_pins(source, parts))
        overrides = seam_latitudes(all_parts, 0, vertices, pinned=pins)
    else:
        overrides = {}
    result = []
    for i, (source, parts, _) in enumerate(prepared):
        if i in affected:
            parts = [fixed[i]]
        if parts is None:
            result.append(source)
        else:
            result.extend(_wrap_polygons(parts, 0, _output_number_converter(source), overrides))
    if check:
        exact = [part for i, (_, parts, _) in enumerate(prepared)
                 for part in ([fixed[i]] if parts is None else parts)]
        return _check_encoded_boundaries(exact, result, unstable)
    return result
