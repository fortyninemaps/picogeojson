""" Planar clipping of unwrapped polygon rings against longitude strips. """

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Sequence
from decimal import Decimal
from fractions import Fraction
from functools import cache
from itertools import chain, islice, pairwise
from math import ceil, floor
from numbers import Rational
from operator import itemgetter
from typing import TypeAlias

from ._typing import LineCoordinates, PolygonCoordinates, Position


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
    shell_ring = coordinates[0]
    world_frame = ((shell_ring[0][1] in (-90, 90) or shell_ring[0][0] in (-180, 180))
                   and _is_world_frame(shell_ring))
    if world_frame:
        refined = _subdivide_frame(shell_ring)
        if refined is not shell_ring:
            coordinates = [refined, *coordinates[1:]]
    if (not any(_crosses_seam(a[0], b[0]) for ring in coordinates if _spans_hemispheres(ring)
                for a, b in pairwise(ring))
            or any(not -180 <= p[0] <= 180 for ring in coordinates for p in ring)):
        return [coordinates]

    shell, pole = _unwrap(coordinates[0], exterior=True)
    if pole or world_frame:
        return _clip_full_longitude(shell, pole, coordinates)

    west = min(p[0] for p in shell)
    east = max(p[0] for p in shell)
    if east - west >= 360:
        raise ValueError("cannot cut a polygon spanning a full turn of longitude")

    rings = [shell]
    for hole_coordinates in coordinates[1:]:
        hole, hole_pole = _unwrap(hole_coordinates, exterior=False)
        if hole_pole:
            raise ValueError("a pole-winding hole requires a shell enclosing that pole")
        first = ceil((west - min(p[0] for p in hole)) / 360)
        last = floor((east - max(p[0] for p in hole)) / 360)
        if first != last:
            raise ValueError("cannot align a polygon hole with its unwrapped shell")
        hole = [_shift(p, first * 360) for p in hole]
        if not _contains_ring(shell, hole):
            raise ValueError("polygon hole lies outside its unwrapped shell")
        rings.append(hole)

    parts: list[PolygonCoordinates] = []
    as_number = _output_number_converter(coordinates)
    for strip in range(floor((west + 180) / 360), ceil((east + 180) / 360)):
        offset = strip * 360
        polygons = _clip_strip(_ring_segments(rings), offset - 180, offset + 180)
        parts.extend(_wrap_polygons(polygons, offset, as_number))
    if not parts:
        raise ValueError("antimeridian cutting produced no polygon area")
    return parts


def _is_world_frame(ring: LineCoordinates) -> bool:
    """Recognise a single traversal of the perimeter in literal coordinates."""
    counterclockwise = None
    circuits = 0
    for a, b in pairwise(ring):
        x, y = a[0], a[1]
        u, v = b[0], b[1]
        if not (-180 <= u <= 180 and -90 <= v <= 90):
            return False
        if x == u and y == v:
            continue
        if y == v and y in (-90, 90):
            forward = (u > x) == (y == -90)
            if y == -90 and min(x, u) <= 0 < max(x, u):
                circuits += 1
        elif x == u and x in (-180, 180):
            forward = (v > y) == (x == 180)
        else:
            return False
        if counterclockwise is not None and counterclockwise != forward:
            return False
        counterclockwise = forward
    return circuits == 1


def _subdivide_frame(ring: LineCoordinates) -> LineCoordinates:
    refined: list[Position] = [ring[0]]
    as_number = _output_number_converter((ring,))
    for a, b in pairwise(ring):
        if a[1] == b[1] and abs(Fraction(a[0]) - Fraction(b[0])) >= 180:
            start, end = tuple(map(Fraction, a)), tuple(map(Fraction, b))
            west, east = sorted((start[0], end[0]))
            for longitude in ((-60, 60) if start[0] < end[0] else (60, -60)):
                if west < longitude < east:
                    refined.append(tuple(map(as_number, _at_longitude(start, end, longitude))))
        refined.append(b)
    return refined if len(refined) != len(ring) else ring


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
    """Count directed turns under the shorter longitude path convention."""
    if not _spans_hemispheres(ring):
        return 0

    turns = 0
    for a, b in pairwise(ring):
        try:
            delta: float | Fraction = b[0] - a[0]
        except (TypeError, ArithmeticError):
            delta = Fraction(b[0]) - Fraction(a[0])
        if delta == 180 or delta == -180 or isinstance(delta, Decimal):
            delta = Fraction(b[0]) - Fraction(a[0])
            if abs(delta) == 180:
                return 0
        if delta < -180:
            turns += 1
        elif delta > 180:
            turns -= 1
    if turns and not _supports_pole_winding(ring):
        return 0
    return turns


def _supports_pole_winding(ring: LineCoordinates) -> bool:
    """Allow one isolated pole contact, counting vertices cyclically."""
    touched = False
    for a, b in pairwise(ring):
        x, y = b[0], b[1]
        if not (-180 <= x <= 180 and -90 <= y <= 90):
            return False
        if y in (-90, 90):
            if a[1] == y and (a[0] == x or (a[0] in (-180, 180) and x in (-180, 180))):
                continue
            if touched:
                return False
            touched = True
    return True


def _shift(point: _Position, longitude_offset: int) -> _Position:
    return (point[0] + longitude_offset, *point[1:])


def _unwrap(coordinates: LineCoordinates, exterior: bool, *, allow_half_turn: bool = False) -> tuple[_Ring, int]:
    # Exact predicates keep coincident crossings and very short edges distinct
    # while building the topology. Convert back to JSON numbers at the end.
    points = (tuple(map(Fraction, position)) for position in coordinates)
    first = next(points)
    previous = first
    ring: _Ring = [first]
    offset = 0
    for point in points:
        delta = point[0] - previous[0]
        if abs(delta) == 180 and not allow_half_turn:
            raise ValueError("cannot cut a polygon with an ambiguous 180-degree edge")
        if delta > 180:
            offset -= 360
        elif delta < -180:
            offset += 360
        position = _shift(point, offset)
        if position != ring[-1]:
            if position[:2] == ring[-1][:2]:
                raise ValueError("conflicting polygon ordinates at a shared vertex")
            ring.append(position)
        previous = point

    if offset:
        if abs(offset) != 360:
            raise ValueError("cannot cut a polygon ring that winds more than once around a pole")
        if not _supports_pole_winding(coordinates):
            raise ValueError("a winding ring requires geographic coordinates and at most one isolated pole contact")
        if len(ring) < 4:
            raise ValueError("cannot cut a polygon with a degenerate ring")
        # The exterior has filled area on its left. A hole encloses the
        # opposite side of its own directed boundary.
        return ring, (offset if exterior else -offset) // 360
    area = _signed_area_twice(ring)
    if len(ring) < 4 or ring[0] != ring[-1] or area == 0:
        raise ValueError("cannot cut a polygon with a degenerate ring")
    return (ring if (area > 0) == exterior else ring[::-1]), 0


def _clip_full_longitude(shell: _Ring, pole: int, coordinates: PolygonCoordinates) -> list[PolygonCoordinates]:
    """Cut a polar cap or a literal world frame and its holes in the same strip."""
    rings = [shell] if pole else []
    literal_holes = []
    filled_poles = [pole] if pole else [-1, 1]
    for hole_coordinates in coordinates[1:]:
        # A literal hole may contain a 180-degree edge even when another
        # hole in the frame needs cutting. Its coordinates already fit the strip.
        literal = not pole and not any(_crosses_seam(a[0], b[0]) for a, b in pairwise(hole_coordinates))
        hole, hole_pole = _unwrap(hole_coordinates, exterior=False, allow_half_turn=literal)
        if not pole and any(not -90 <= point[1] <= 90 for point in hole):
            raise ValueError("polygon hole lies outside its world frame")
        if hole_pole:
            if hole_pole not in filled_poles:
                raise ValueError("a pole-winding hole requires a shell enclosing that pole")
            filled_poles.remove(hole_pole)
        if literal:
            literal_holes.append(hole)
        else:
            rings.append(hole)

    segments = chain(_periodic_segments(rings), _ring_segments(literal_holes))
    polygons = _clip_strip(segments, -180, 180, poles=filled_poles,
                           frame=None if pole else shell)
    if not polygons:
        raise ValueError("antimeridian cutting produced no polygon area")
    return _wrap_polygons(polygons, 0, _output_number_converter(coordinates))


def _ring_segments(rings: Iterable[_Ring]) -> Iterator[_Segment]:
    for ring in rings:
        yield from pairwise(ring)


def _periodic_segments(rings: Sequence[_Ring]) -> Iterator[_Segment]:
    # Project each edge into the canonical strip. A short edge meets at most
    # two copies of the strip, even when its ring backtracks across the seam.
    for a, b in _ring_segments(rings):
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


def _clip_strip(segments: Iterable[_Segment], west: int, east: int, *,
                poles: Sequence[int] = (), frame: _Ring | None = None) -> list[_Polygon]:
    upward_seams: dict[int | Fraction, bool] = {west: False, east: True}
    positions: dict[_XY, _Position] = {}
    edges: list[_Edge] = []
    balance: Counter[_XY] = Counter()
    pole_sides = {Fraction(90 * pole): pole for pole in poles}
    pole_events: Counter[_XY] = Counter()

    def remember(point: _Position) -> _XY:
        xy = (point[0], point[1])
        if positions.setdefault(xy, point) != point:
            raise ValueError("conflicting polygon ordinates at a shared vertex")
        return xy

    for a, b in segments:
        if max(a[0], b[0]) < west or min(a[0], b[0]) > east:
            continue
        if a[0] == b[0] and a[0] in upward_seams:
            # Rebuild seam edges from the winding imbalance. Retain the
            # original vertices of edges with area on the strip side.
            if (b[1] > a[1]) == upward_seams[a[0]]:
                remember(a)
                remember(b)
            continue
        clipped_start = (a if west <= a[0] <= east
                         else _at_longitude(a, b, west if a[0] < west else east))
        clipped_end = (b if west <= b[0] <= east
                       else _at_longitude(a, b, west if b[0] < west else east))
        if clipped_start[:2] == clipped_end[:2]:
            continue
        start, end = remember(clipped_start), remember(clipped_end)
        if pole_sides and start[1] == end[1] and start[1] in pole_sides:
            left, right = sorted((start, end))
            pole = pole_sides[start[1]]
            direction = pole if start == right else -pole
            pole_events[left] += direction
            pole_events[right] -= direction
        else:
            edges.append((start, end))
            balance[start] -= 1
            balance[end] += 1

    if frame is not None:
        # The frame is already cut. Keep its vertices on surviving intervals.
        # A hole endpoint supplies the ordinates where a notch meets the frame.
        for point in frame:
            positions.setdefault((point[0], point[1]), point)

    for pole_latitude, pole in pole_sides.items():
        # Join the two vertical seams along the pole. Subdivide this edge
        # so it survives another cut, and subtract any coincident hole edges.
        if frame is None:
            for lon in (west, -60, 60, east):
                corner = (Fraction(lon), pole_latitude)
                positions.setdefault(corner, corner)
        pole_events[(Fraction(west), pole_latitude)] += 1
        pole_events[(Fraction(east), pole_latitude)] -= 1
        flow = 0
        for left, right in pairwise(sorted(xy for xy in positions if xy[1] == pole_latitude)):
            flow += pole_events[left]
            if flow == 1:
                start, end = (right, left) if pole > 0 else (left, right)
                edges.append((start, end))
                balance[start] -= 1
                balance[end] += 1
            elif flow != 0:
                raise ValueError("ambiguous polygon boundary along the pole")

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
    for boundary in _trace_rings(edges):
        area = _signed_area_twice(boundary)
        if area > 0:
            shells.append([boundary])
        elif area < 0:
            holes.append(boundary)
        else:
            raise ValueError("antimeridian cutting produced a degenerate ring")
    for hole in holes:
        owners = [polygon for polygon in shells if _contains_ring(polygon[0], hole)]
        if len(owners) != 1:
            raise ValueError("cannot assign a clipped polygon hole to a shell")
        owners[0].append(hole)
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


def _wrap_polygons(polygons: Sequence[_Polygon], offset: int,
                   as_number: Callable[[Fraction], float]) -> list[PolygonCoordinates]:
    exact_vertices: dict[tuple[float, ...], _Position] = {}

    def wrap(point: _Position) -> tuple[float, ...]:
        result = tuple(map(as_number, _shift(point, -offset)))
        x, y = result[:2]
        if (x in (-180, 180) and point[0] != x + offset) or (y in (-90, 90) and point[1] != y):
            raise ValueError("polygon vertex rounds onto the seam or a pole at floating-point precision")
        if exact_vertices.setdefault(result[:2], point[:2]) != point[:2]:
            raise ValueError("distinct polygon vertices collapse at floating-point precision")
        return result

    return [[[wrap(point) for point in ring] for ring in polygon] for polygon in polygons]
