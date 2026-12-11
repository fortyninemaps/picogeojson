""" Planar clipping of unwrapped polygon rings against longitude strips. """

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Sequence
from fractions import Fraction
from itertools import chain, islice, pairwise
from typing import NamedTuple, TypeAlias

from ._typing import LineCoordinates, MultiPolygonCoordinates, PolygonCoordinates, Position
from .clipping_precision import (certify_conversion, needs_seam_rounding,
                                 output_number_converter, place_seam_latitudes)
from .clipping_topology import (Edge, ExactPolygon, ExactPosition, ExactRing, VertexIndex,
                                XY, node_contacts, position_at_node)
from .longitude import LongitudeFrame, crosses_seam, spans_hemispheres
from .orientation import signed_area_twice


_Segment: TypeAlias = tuple[ExactPosition, ExactPosition]


class PreparedPolygon(NamedTuple):
    source: PolygonCoordinates
    exact_parts: list[ExactPolygon] | None
    needs_half_turn_repair: bool
    check_frame: bool = False

    def seam_pins(self) -> Iterator[Fraction]:
        """Find authored seam latitudes retained by this member after cutting."""
        authored = {Fraction(p[1]) for ring in self.source for p in ring if p[0] in (-180, 180)}
        if self.exact_parts is None:
            yield from authored
        elif authored:
            yield from (p[1] for polygon in self.exact_parts for ring in polygon for p in ring
                        if p[0] in (-180, 180) and p[1] in authored)


def clip_polygon(coordinates: PolygonCoordinates) -> list[PolygonCoordinates]:
    """Cut normalised longitude/latitude rings at the antimeridian."""
    return list(clip_polygons([coordinates]))


def prepare_polygon(coordinates: PolygonCoordinates) -> PreparedPolygon:
    """Prepare the rings and cut them into exact parts when required."""
    frame, *hole_frames = map(LongitudeFrame.from_ring, coordinates)
    if frame is not None:
        refined = _subdivide_frame(coordinates[0])
        if refined is not coordinates[0]:
            coordinates = [refined, *coordinates[1:]]
        # Subdivision already checked every frame edge. Only a higher-precision
        # longitude can cross the seam on conversion to a float.
        if len(coordinates) == 1 and not _has_high_precision_xy(coordinates):
            return PreparedPolygon(coordinates, None, False)
    crosses, unstable = False, False
    for ring in coordinates:
        if spans_hemispheres(ring):
            for a, b in pairwise(ring):
                x, u = a[0], b[0]
                if crosses_seam(x, u):
                    crosses = True
                elif ((type(x) not in (int, float) or type(u) not in (int, float))
                      and -180 <= x <= 180 and -180 <= u <= 180 and crosses_seam(float(x), float(u))):
                    unstable = True
    touches_frame = any(hole_frames) or (frame is not None and any(
        p[0] in (-180, 180) or p[1] in frame for hole in coordinates[1:] for p in hole))
    if not (crosses or unstable or touches_frame):
        # A frame may only need subdivision. Its parallels must still remain
        # distinct from one another and from neighboring members on encoding.
        return PreparedPolygon(coordinates, None, False,
                               check_frame=frame is not None and _has_high_precision_xy(coordinates))
    if any(not -180 <= p[0] <= 180 for ring in coordinates for p in ring):
        return PreparedPolygon(coordinates, None, False)

    shell, pole = _unwrap(coordinates[0], exterior=True)
    limits = frame if frame is not None else LongitudeFrame.for_pole(pole)
    parallels = {Fraction(y): side for y, side in zip(limits, (-1, 1)) if y is not None}
    # The boundary sweep supplies the seam sides and limiting parallels.
    # A non-rectangular band also contributes its varying shore directly.
    boundaries: list[Iterable[_Segment]] = []
    if frame is None:
        boundaries.append(_periodic_segments(shell))
    else:
        boundaries.append((a, b) for a, b in pairwise(shell)
                          if not (a[0] == b[0] and a[0] in (-180, 180))
                          and not (a[1] == b[1] and a[1] in frame))
    for hole_coordinates, hole_frame in zip(coordinates[1:], hole_frames):
        if hole_frame is not None:
            hole_coordinates = _subdivide_frame(hole_coordinates)
        hole, hole_pole = _unwrap(hole_coordinates, exterior=False)
        if frame is not None and any((frame.south is not None and p[1] < frame.south)
                                     or (frame.north is not None and p[1] > frame.north) for p in hole):
            raise ValueError("polygon hole lies outside its full-width frame")
        if hole_pole:
            latitude = Fraction(hole_pole * 90)
            if parallels.get(latitude) != hole_pole:
                raise ValueError("a pole-winding hole requires a shell enclosing that pole")
            del parallels[latitude]
        boundaries.append(_periodic_segments(hole) if hole_frame is None else pairwise(hole))

    polygons = _clip_strip(boundaries, parallels=parallels, frame=shell if frame is not None else None)
    if not polygons:
        raise ValueError("antimeridian cutting produced no polygon area")
    return PreparedPolygon(coordinates, polygons, unstable)


def _subdivide_frame(ring: LineCoordinates) -> LineCoordinates:
    refined: list[Position] = [ring[0]]
    as_number = output_number_converter((ring,))
    for a, b in pairwise(ring):
        if a[1] != b[1] and crosses_seam(a[0], b[0]):
            raise ValueError("ambiguous sloping frame edge requires intermediate longitudes")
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


def exact_polygon(polygon: PolygonCoordinates) -> ExactPolygon:
    return [[tuple(map(Fraction, p)) for p in ring] for ring in polygon]


def _has_high_precision_xy(polygon: PolygonCoordinates) -> bool:
    return any(type(p[0]) not in (int, float) or type(p[1]) not in (int, float)
               for ring in polygon for p in ring)


def _check_encoded_boundaries(exact: list[ExactPolygon], output: list[PolygonCoordinates],
                              unstable: bool) -> list[PolygonCoordinates]:
    """Verify high-precision vertices survive encoding and stabilise literal half turns."""
    native: list[ExactPolygon] = [[[(Fraction(float(p[0])), Fraction(float(p[1])),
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
    native, latitudes = place_seam_latitudes(native, meridian=0, pinned=authored)
    result: list[PolygonCoordinates] = []
    for polygon, source in zip(native, output):
        if latitudes:
            for ring in polygon:
                for i, p in enumerate(ring):
                    if p[0] == 0 and p[1] in latitudes:
                        ring[i] = (p[0], Fraction(latitudes[p[1]]), *p[2:])
        result.extend(_encode_polygons([polygon], output_number_converter(source), {}))
    return result


def _shift(point: ExactPosition, longitude_offset: int) -> ExactPosition:
    if not longitude_offset:
        return point
    return (point[0] + longitude_offset, *point[1:])


def _join_position(a: ExactPosition, b: ExactPosition) -> ExactPosition:
    """Keep all supplied ordinates at one horizontal position."""
    longer, shorter = (a, b) if len(a) >= len(b) else (b, a)
    if longer[:len(shorter)] != shorter:
        raise ValueError("conflicting polygon ordinates at a shared vertex")
    return longer


def _unwrap(coordinates: LineCoordinates, exterior: bool) -> tuple[ExactRing, int]:
    # Exact predicates keep coincident crossings and very short edges distinct
    # while building the topology. Convert back to JSON numbers at the end.
    points = (tuple(map(Fraction, position)) for position in coordinates)
    first = next(points)
    previous = first
    ring: ExactRing = [first]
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
        # The lift is open. Two half turns suffice even if the closing
        # seam aliases merged. The assembled planar cycles must have area.
        # The exterior has filled area on its left. A hole encloses the
        # opposite side of its own directed boundary.
        return ring, (offset if exterior else -offset) // 360
    area = signed_area_twice(ring)
    if len(ring) < 4 or ring[0] != ring[-1] or area == 0:
        raise ValueError("cannot cut a polygon with a degenerate ring")
    return (ring if (area > 0) == exterior else ring[::-1]), 0


def _periodic_segments(ring: ExactRing) -> Iterator[_Segment]:
    """Follow the lifted ring, changing strips only when an edge leaves one."""
    offset = 0
    a = ring[0]
    for point in islice(ring, 1, None):
        b = _shift(point, offset)
        if -180 <= b[0] <= 180:
            yield a, b
            if a[0] == b[0] and a[0] in (-180, 180):
                # A vertical seam edge belongs to both copies of the strip.
                shift = -360 if a[0] == 180 else 360
                yield _shift(a, shift), _shift(b, shift)
        else:
            seam = 180 if b[0] > 180 else -180
            offset -= 2 * seam
            contact = a if a[0] == seam else _at_longitude(a, b, seam)
            b = _shift(point, offset)
            other = _shift(contact, -2 * seam)
            # Emit the western strip first, independent of traversal direction.
            if seam < 0:
                yield other, b
            if a is not contact:
                yield a, contact
            if seam > 0:
                yield other, b
        a = b


def _point_location(point: ExactPosition, ring: Sequence[ExactPosition]) -> int:
    """ Return 1 inside, -1 outside, and 0 on the boundary. """
    x, y = point[:2]
    inside = False
    for a, b in pairwise(ring):
        if (a[1] < y and b[1] < y) or (a[1] > y and b[1] > y):
            continue
        cross = (b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])
        if (cross == 0 and min(a[0], b[0]) <= x <= max(a[0], b[0])
                and min(a[1], b[1]) <= y <= max(a[1], b[1])):
            return 0
        if (a[1] > y) != (b[1] > y) and (cross > 0) == (b[1] > a[1]):
            inside = not inside
    return 1 if inside else -1


def _contains_ring(shell: Sequence[ExactPosition], hole: Sequence[ExactPosition]) -> bool:
    # A hole can touch its shell at an isolated vertex.
    for point in hole[:-1]:
        location = _point_location(point, shell)
        if location != 0:
            return location == 1
    return False


def _at_longitude(a: ExactPosition, b: ExactPosition, longitude: int) -> ExactPosition:
    fraction = (longitude - a[0]) / (b[0] - a[0])
    return (Fraction(longitude), *(start + (end - start) * fraction
                                   for start, end in zip(a[1:], b[1:])))


def _clip_strip(boundaries: Sequence[Iterable[_Segment]], *,
                parallels: dict[Fraction, int], frame: ExactRing | None) -> list[ExactPolygon]:
    west, east = -180, 180
    upward_seams: dict[int | Fraction, bool] = {west: False, east: True}
    positions: dict[XY, ExactPosition] = {}
    edges: list[Edge] = []
    balance: Counter[XY] = Counter()
    sides = {Fraction(-90): -1, Fraction(90): 1, **parallels}
    events: Counter[XY] = Counter()
    source_rings: dict[Edge, int] = {}
    elevated_edges: dict[Edge, _Segment] = {}
    elevated_sides: list[tuple[ExactPosition, ExactPosition, bool]] = []

    def remember(point: ExactPosition) -> XY:
        xy = (point[0], point[1])
        previous = positions.setdefault(xy, point)
        if previous != point:
            positions[xy] = _join_position(previous, point)
        return xy

    def add_edge(start: XY, end: XY) -> None:
        edges.append((start, end))
        if start[0] in upward_seams:
            balance[start] -= 1
        if end[0] in upward_seams:
            balance[end] += 1

    segments = ((owner, a, b) for owner, boundary in enumerate(boundaries) for a, b in boundary)
    for owner, a, b in segments:
        if a[0] == b[0] and a[0] in upward_seams:
            # Rebuild seam edges from the winding imbalance. Retain the
            # original vertices of edges with area on the strip side.
            if (b[1] > a[1]) == upward_seams[a[0]]:
                remember(a)
                remember(b)
                if len(a) > 2 and len(b) > 2:
                    elevated_sides.append((a, b, False))
            continue
        start, end = remember(a), remember(b)
        if start[1] == end[1] and start[1] in sides:
            left, right = sorted((start, end))
            side = sides[start[1]]
            direction = side if start == right else -side
            events[left] += direction
            events[right] -= direction
            if len(a) > 2 and len(b) > 2:
                elevated_sides.append((a, b, False))
        else:
            add_edge(start, end)
            if len(boundaries) > 1:
                source_rings[start, end] = owner
                if len(a) > 2 and len(b) > 2:
                    elevated_edges[start, end] = (a, b)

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
                add_edge(start, end)
            elif flow != 0:
                raise ValueError("ambiguous polygon boundary along a limiting parallel")

    for seam, upward in upward_seams.items():
        vertices = sorted((xy for xy in positions if xy[0] == seam), reverse=not upward)
        flow = 0
        for start, end in pairwise(vertices):
            # All boundaries keep filled area on the left. At a seam, one
            # unmatched incoming edge opens a filled interval in that direction.
            flow += balance[start]
            if flow == 1:
                edges.append((start, end))
            elif flow != 0:
                raise ValueError("ambiguous polygon boundary along the antimeridian")
        if vertices and flow + balance[vertices[-1]] != 0:
            raise ValueError("unclosed polygon boundary along the antimeridian")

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
                node = position_at_node(a, b, xy)
                if not is_frame or node[:len(positions[xy])] == positions[xy]:
                    remember(node)

    def interpolate_contact(edge: Edge, xy: XY) -> None:
        if edge in elevated_edges:
            a, b = elevated_edges[edge]
            remember(position_at_node(a, b, xy))

    if source_rings:
        edges = node_contacts(edges, source_rings, interpolate_contact if elevated_edges else None)
    return [[[positions[xy] for xy in ring] for ring in polygon] for polygon in _assemble_polygons(edges)]


def _assemble_polygons(edges: Sequence[Edge]) -> list[list[list[XY]]]:
    """Trace the boundary rings and assign each hole to its containing shell."""
    shells: list[list[list[XY]]] = []
    holes: list[list[XY]] = []
    for boundary in _trace_rings(edges):
        area = signed_area_twice(boundary)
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
    return shells


def _clockwise_turn(start: XY, vertex: XY, end: XY) -> tuple[int, Fraction | int]:
    """ Order outgoing rays clockwise from the reversed incoming ray. """
    ax, ay = start[0] - vertex[0], start[1] - vertex[1]
    bx, by = end[0] - vertex[0], end[1] - vertex[1]
    cross = ay * bx - ax * by
    dot = ax * bx + ay * by
    if cross == 0:
        return (0 if dot > 0 else 2, 0)
    return (1 if cross > 0 else 3, -dot / cross)


def _trace_rings(edges: Sequence[Edge]) -> Iterator[list[XY]]:
    outgoing: defaultdict[XY, list[int]] = defaultdict(list)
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


def _encode_polygons(polygons: Sequence[ExactPolygon], as_number: Callable[[Fraction], float],
                     latitudes: dict[Fraction, float]) -> list[PolygonCoordinates]:
    exact_vertices: dict[tuple[float, ...], ExactPosition] = {}

    def encode(point: ExactPosition) -> tuple[float, ...]:
        result = tuple(map(as_number, point))
        x, y = result[:2]
        if latitudes and point[0] in (-180, 180) and point[1] in latitudes:
            y = latitudes[point[1]]
            result = (x, y, *result[2:])
        if (x in (-180, 180) and point[0] != x) or (y in (-90, 90) and point[1] != y):
            raise ValueError("polygon vertex rounds onto the seam or a pole at floating-point precision")
        if exact_vertices.setdefault(result[:2], point[:2]) != point[:2]:
            raise ValueError("distinct polygon vertices collapse at floating-point precision")
        return result

    return [[[encode(point) for point in ring] for ring in polygon] for polygon in polygons]


def clip_polygons(coordinates: MultiPolygonCoordinates) -> MultiPolygonCoordinates:
    """Cut members together, returning the original sequence when no work is needed."""
    if not any(map(spans_hemispheres, chain.from_iterable(coordinates))):
        return coordinates

    prepared = [prepare_polygon(member) for member in coordinates]
    if all(member.exact_parts is None and not member.check_frame for member in prepared):
        if all(member.source is source for member, source in zip(prepared, coordinates)):
            return coordinates
        return [member.source for member in prepared]

    repair = any(member.needs_half_turn_repair for member in prepared)
    check = repair or any(_has_high_precision_xy(member.source) for member in prepared)
    moving = any(needs_seam_rounding(part) for member in prepared if member.exact_parts is not None
                 for part in member.exact_parts)

    # Preserve member order in the shared solve and the output. An uncut member
    # can constrain a neighbour even when its own coordinates pass through.
    exact: list[ExactPolygon] = []
    fixed_rings: list[LineCoordinates] = []
    to_encode: dict[int, slice] = {}
    for i, member in enumerate(prepared):
        start = len(exact)
        if member.exact_parts is not None:
            exact.extend(member.exact_parts)
            to_encode[i] = slice(start, len(exact))
        elif check or (moving and any(p[0] in (-180, 180) for ring in member.source for p in ring)):
            part = exact_polygon(member.source)
            exact.append(part)
            if moving and needs_seam_rounding(part):
                to_encode[i] = slice(start, len(exact))
        elif moving:
            # An uncut member away from the seam can contribute contacts
            # but cannot itself move. Defer conversion until the spatial query.
            fixed_rings.extend(member.source)

    latitudes = {}
    if moving:
        pins = (y for member in prepared for y in member.seam_pins())
        exact, latitudes = place_seam_latitudes(exact, pinned=pins, fixed_rings=fixed_rings)

    result = []
    for i, member in enumerate(prepared):
        if i in to_encode:
            result.extend(_encode_polygons(exact[to_encode[i]], output_number_converter(member.source), latitudes))
        else:
            result.append(member.source)
    if check:
        result = _check_encoded_boundaries(exact, result, repair)
    # A cut can itself produce a full-width frame. Normalize its half turns
    # now so that a second cut leaves the same coordinates.
    for i, part in enumerate(result):
        if LongitudeFrame.from_ring(part[0]) is not None:
            shell = _subdivide_frame(part[0])
            if shell is not part[0]:
                result[i] = [shell, *part[1:]]
    return result
