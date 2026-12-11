"""Preserve clipped boundaries when converting coordinates to output numbers."""

from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from decimal import Decimal
from fractions import Fraction
from functools import cache
from itertools import chain, islice, pairwise
from math import ceil, floor, gcd, inf, nextafter
from numbers import Rational
from typing import Literal

from ._typing import LineCoordinates, PolygonCoordinates, Position
from .clipping_topology import ExactPolygon, ExactRing, VertexIndex, XY, position_at_node
from .longitude import crosses_seam


_JSON_INT_MIN = -(1 << 63)
_JSON_INT_MAX = (1 << 64) - 1


def output_number_converter(source: PolygonCoordinates) -> Callable[[Fraction], float]:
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


def short_output_edges(path: LineCoordinates, digits: int | None, *, frame: bool = False) -> LineCoordinates:
    """Keep the intended route on reload, including newly flat frame edges."""
    # The splitter has already classified native, unrounded longitudes.
    if digits is None and all(type(p[0]) in (int, float) for p in path):
        return path
    result: list[Position] | None = None
    for i, (a, b) in enumerate(pairwise(path)):
        x, u = a[0], b[0]
        half_turn = frame and a[1] == b[1] and abs(Fraction(x) - Fraction(u)) == 180
        if half_turn or (-180 <= x <= 180 and -180 <= u <= 180
                         and crosses_seam(float(x), float(u))
                         and (digits is not None or not crosses_seam(x, u))):
            if result is None:
                result = list(path[:i + 1])
            as_number = output_number_converter((path,))
            if digits is None:
                result.append([as_number((Fraction(v) + Fraction(w)) / 2)
                               for v, w in zip(a, b)])
            else:
                start = tuple(Fraction(str(v)) for v in a)
                delta = tuple(Fraction(str(v)) - v0 for v0, v in zip(start, b))
                scale = Fraction(10) ** digits
                # Only lattice points keep both the grid and the segment.
                steps = gcd(int(delta[0] * scale), int(delta[1] * scale))
                if steps < 2:
                    raise ValueError("rounded edge cannot be subdivided at the requested precision")
                for step in sorted({steps // 2, (steps + 1) // 2}):
                    result.append([as_number(round(v + d * step / steps, digits))
                                   for v, d in zip(start, delta)])
        if result is not None:
            result.append(b)
    return path if result is None else result


def certify_conversion(source: Sequence[ExactPolygon], target: Sequence[ExactPolygon]) -> None:
    """Check the embedding while rounding longitude, then latitude, to floats."""
    for moving_axis in (0, 1):
        positions: dict[XY, Fraction] = {}
        edges: set[tuple[XY, XY]] = set()
        for old_polygon, new_polygon in zip(source, target, strict=True):
            for old_ring, new_ring in zip(old_polygon, new_polygon, strict=True):
                ring = []
                for old, new in zip(old_ring, new_ring, strict=True):
                    # Each phase moves only the second coordinate in this chart.
                    p = (old[1], old[0]) if moving_axis == 0 else (new[0], old[1])
                    goal = new[moving_axis]
                    if abs(goal) == (180 if moving_axis == 0 else 90) and goal != p[1]:
                        raise ValueError("polygon vertex rounds onto the seam or a pole at floating-point precision")
                    if positions.setdefault(p, goal) != goal:
                        raise ValueError("a shared vertex separates at floating-point precision")
                    ring.append(p)
                edges.update(pairwise(ring))

        moved = {p for p, value in positions.items() if p[1] != value}
        if not moved:
            continue
        all_vertices, changed_vertices = VertexIndex(positions), VertexIndex(moved)
        # Preserve the order along edges parallel to this coordinate move.
        for a, b in pairwise(all_vertices.by_x):
            if a[0] == b[0] and positions[a] >= positions[b]:
                raise ValueError("distinct polygon vertices collapse at floating-point precision")
        displacement = max(abs(positions[p] - p[1]) for p in moved)
        for a, b in edges:
            if a[0] == b[0]:
                continue
            dx, dy = b[0] - a[0], b[1] - a[1]
            after = positions[b] - positions[a]
            west, east = sorted((a[0], b[0]))
            south = min(a[1], b[1], positions[a], positions[b]) - displacement
            north = max(a[1], b[1], positions[a], positions[b]) + displacement
            index = all_vertices if a in moved or b in moved else changed_vertices
            for p in index.query(west, south, east, north):
                if west < p[0] < east:
                    # At fixed longitude in this chart, the signed distance
                    # from vertex to edge varies linearly throughout the move.
                    old_side = dx*(p[1] - a[1]) - dy*(p[0] - a[0])
                    new_side = dx*(positions[p] - positions[a]) - after*(p[0] - a[0])
                    if (old_side > 0) != (new_side > 0) or (old_side < 0) != (new_side < 0):
                        raise ValueError("cannot preserve polygon topology at floating-point precision")


def _node_seam_contacts(ring: ExactRing, vertices: VertexIndex,
                        meridians: tuple[int, ...], *,
                        pinned: set[Fraction] | None = None) -> ExactRing:
    """Retain fixed contacts along edges whose seam latitude will move."""
    refined = [ring[0]]
    for a, b in pairwise(ring):
        if a[0] != b[0] and any(p[0] in meridians and
                                  (float(p[1]) != p[1] or (pinned is not None and p[1] not in pinned))
                                  for p in (a, b)):
            for xy in vertices.on_segment((a[0], a[1]), (b[0], b[1])):
                refined.append(position_at_node(a, b, xy))
        refined.append(b)
    return refined if len(refined) != len(ring) else ring


def _preserves_incidence(vertices: VertexIndex, start: XY, seam: Fraction,
                         y: Fraction, target: Fraction) -> bool:
    # Rotating the segment from (seam,y) to (seam,target) sweeps out a
    # triangle. A fixed vertex on or inside it would change incidence.
    ax, ay = start
    left, right = sorted((ax, seam))
    low, high = min(ay, y, target), max(ay, y, target)
    dx, before, after = seam - ax, y - ay, target - ay
    for x, v in vertices.query(left, low, right, high):
        if x != ax:
            # Compare without division even for a west-facing triangle.
            height = dx * (v - ay)
            a, b = (x - ax) * before, (x - ax) * after
            if min(a, b) <= height <= max(a, b):
                return False
    return True


def needs_seam_rounding(polygon: ExactPolygon, meridians: tuple[int, ...] = (-180, 180)) -> bool:
    return any(p[0] in meridians and p[1] != float(p[1]) for ring in polygon for p in ring)


def _contact_index(polygons: Sequence[ExactPolygon], fixed_rings: Iterable[LineCoordinates],
                   meridian: Literal[0, 180]) -> VertexIndex:
    """Index only vertices reachable by an edge incident to a moving meridian."""
    rings = list(chain.from_iterable(polygons))
    west, east = -meridian, meridian
    if meridian == 180:
        # A change in latitude cannot extend an edge's longitude interval.
        # Round the bounds outwards to filter native points before conversion.
        # Even exact crossings may move on retry, but the poles stay pinned.
        for ring in rings:
            for a, b in pairwise(ring):
                if a[0] == b[0] or (a[1] == b[1] and a[1] in (-90, 90)):
                    continue
                if a[0] == -180 or b[0] == -180:
                    west = max(west, ceil(max(a[0], b[0])))
                if a[0] == 180 or b[0] == 180:
                    east = min(east, floor(min(a[0], b[0])))

    # Only interior contacts count. At Greenwich both bounds are zero,
    # so all off-meridian vertices remain candidates.
    seams = (-meridian, meridian)
    exact = ((p[0], p[1]) for ring in rings for p in ring
             if (p[0] < west or p[0] > east) and p[0] not in seams)
    fixed = ((Fraction(p[0]), Fraction(p[1])) for ring in fixed_rings for p in ring
             if p[0] < west or p[0] > east)
    return VertexIndex(chain(exact, fixed))


def place_seam_latitudes(
    polygons: list[ExactPolygon], *, pinned: Iterable[Fraction], meridian: Literal[0, 180] = 180,
    fixed_rings: Iterable[LineCoordinates] = (),
) -> tuple[list[ExactPolygon], dict[Fraction, float]]:
    """Place shared intersections, accounting for fixed rings away from the seam."""
    meridians = (-180, 180) if meridian else (0,)
    moving = [i for i, polygon in enumerate(polygons) if needs_seam_rounding(polygon, meridians)]
    if not moving:
        return polygons, {}

    vertices = _contact_index(polygons, fixed_rings, meridian)
    refined = polygons.copy()
    for i in moving:
        refined[i] = [_node_seam_contacts(ring, vertices, meridians) for ring in polygons[i]]
    try:
        return refined, _seam_assignment(refined, meridians, vertices)
    except ValueError:
        fixed = {Fraction(-90), Fraction(90), *pinned}
        # An exactly representable generated intersection can move if its
        # original latitude leaves too little room for a nearby crossing.
        if not any(p[0] in meridians and p[1] not in fixed and p[1] == float(p[1])
                   for poly in polygons for ring in poly for p in ring):
            raise

    refined = [[_node_seam_contacts(ring, vertices, meridians, pinned=fixed) for ring in poly]
               for poly in polygons]
    return refined, _seam_assignment(refined, meridians, vertices, fixed)


def _seam_assignment(polygons: Sequence[ExactPolygon], boundaries: tuple[int, ...],
                     vertices: VertexIndex, pinned: set[Fraction] | None = None) -> dict[Fraction, float]:
    neighbors: defaultdict[Fraction, list[tuple[XY, Fraction]]] = defaultdict(list)
    for polygon in polygons:
        for ring in polygon:
            for a, b in pairwise(ring):
                if a[0] in boundaries:
                    incident = neighbors[a[1]]
                    if b[0] != a[0]:
                        incident.append(((b[0], b[1]), a[0]))
                if b[0] in boundaries and b[0] != a[0]:
                    neighbors[b[1]].append(((a[0], a[1]), b[0]))

    moving = {y for y in neighbors if y != float(y) or (pinned is not None and y not in pinned)}

    @cache
    def safe(y: Fraction, value: float) -> bool:
        if y == value:
            return True
        if y not in moving:
            return False
        candidate = Fraction(value)
        return (-90 < value < 90 and all(_preserves_incidence(vertices, start, side, y, candidate)
                                         for start, side in neighbors[y]))

    events = sorted(neighbors)
    if (all(float(a) < float(b) for a, b in pairwise(events))
            and all(safe(y, float(y)) for y in moving)):
        return {}

    # A strictly increasing upper bound, at most one extra ulp per preceding
    # event. Taking the componentwise minimum of any feasible layout and this
    # bound preserves strict order and moves each changed point toward its
    # exact latitude. It therefore preserves feasibility.
    latest: dict[Fraction, float] = {}
    previous = -inf
    for y in events:
        ceiling = float(y)
        if ceiling < y:
            ceiling = nextafter(ceiling, inf)
        previous = latest[y] = max(ceiling, nextafter(previous, inf))

    # Work southwards to find the largest feasible latitude for each event.
    # Safe positions are an interval containing the exact latitude: the swept
    # triangle only grows as a proposed placement moves away from that point.
    limit = inf
    for y in reversed(events):
        limit = min(latest[y], nextafter(limit, -inf))
        if not safe(y, limit):
            ceiling = float(y)
            if ceiling < y:
                ceiling = nextafter(ceiling, inf)
            if ceiling > limit:
                raise ValueError("cannot preserve polygon topology at floating-point precision")
            if safe(y, ceiling):
                good, bad = ceiling, limit
                while nextafter(good, inf) < bad:
                    middle = (good + bad) / 2
                    if safe(y, middle):
                        good = middle
                    else:
                        bad = middle
                limit = good
            else:
                limit = nextafter(ceiling, -inf)
                if not safe(y, limit):
                    raise ValueError("cannot preserve polygon topology at floating-point precision")
        latest[y] = limit

    # Prefer the nearest float, reserving enough room for every later event.
    result = {}
    previous = -inf
    for y in events:
        previous = min(max(float(y), nextafter(previous, inf)), latest[y])
        if not safe(y, previous):
            previous = nextafter(previous, inf)
        if previous != float(y):
            result[y] = previous
    return result
