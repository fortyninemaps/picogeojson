from collections.abc import Sequence
from fractions import Fraction

from ._typing import LineCoordinates


def _isleft(p: Sequence[float | Fraction], p0: Sequence[float | Fraction],
            p1: Sequence[float | Fraction]) -> bool:
    return ((p1[0]-p0[0])*(p[1]-p0[1]) - (p[0]-p0[0])*(p1[1]-p0[1])) > 0

# ensures that Polygon rings are counter-clockwise
def is_counterclockwise(ring: LineCoordinates) -> bool:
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

    before, at, after = vertices[previous], vertices[corner], vertices[following]
    try:
        return _isleft(before, at, after)
    except (ArithmeticError, TypeError):
        # Decimal and float coordinates are comparable but cannot be subtracted.
        return _isleft(*((Fraction(p[0]), Fraction(p[1])) for p in (before, at, after)))

