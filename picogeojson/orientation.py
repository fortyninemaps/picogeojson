from collections.abc import Sequence
from fractions import Fraction
from itertools import pairwise

from ._typing import LineCoordinates, PolygonCoordinates


def is_counterclockwise(ring: LineCoordinates) -> bool:
    """Determine a simple ring's winding from the turn at its lowest corner."""
    vertices = ring[:-1]
    count = len(vertices)
    corner = count - 1
    xmin, ymin = vertices[corner][0], vertices[corner][1]
    for i, pt in enumerate(vertices):
        if pt[1] < ymin or (pt[1] == ymin and pt[0] < xmin):
            corner = i
            ymin = pt[1]
            xmin = pt[0]

    # Repeated horizontal positions have no direction, even if their heights differ.
    previous = (corner - 1) % count
    while previous != corner and vertices[previous][0] == xmin and vertices[previous][1] == ymin:
        previous = (previous - 1) % count
    if previous == corner:
        return False

    following = (corner + 1) % count
    while vertices[following][0] == xmin and vertices[following][1] == ymin:
        following = (following + 1) % count

    before, after = vertices[previous], vertices[following]
    # At the lowest, leftmost corner, neighbours on opposite sides in x
    # determine the turn by inspection. Both neighbours differ from the corner.
    if before[0] <= xmin <= after[0]:
        return before[0] != after[0]
    if after[0] <= xmin <= before[0]:
        return False

    # For a narrow angle, rounded products can cancel even though the three
    # source positions are distinct and noncollinear.
    x, y = Fraction(xmin), Fraction(ymin)
    return ((Fraction(after[0]) - x) * (Fraction(before[1]) - y)
            > (Fraction(before[0]) - x) * (Fraction(after[1]) - y))


def planar_polygon_rings(rings: PolygonCoordinates) -> list[LineCoordinates]:
    """Copy closed rings, orienting the exterior counterclockwise and holes clockwise."""
    return [list(reversed(ring)) if bool(i) is is_counterclockwise(ring) else list(ring)
            for i, ring in enumerate(rings)]


def signed_area_twice(ring: Sequence[tuple[Fraction, ...]]) -> Fraction | int:
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in pairwise(ring))
