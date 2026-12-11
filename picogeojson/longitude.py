"""The longitude conventions shared by geographic rings, lines and bounds."""

from collections.abc import Callable
from decimal import Decimal
from fractions import Fraction
from itertools import pairwise
from operator import itemgetter
from typing import NamedTuple

from ._typing import LineCoordinates, Position


_longitude: Callable[[Position], float] = itemgetter(0)


def crosses_seam(a: float, b: float) -> bool:
    """Take the shorter longitude step, retaining the given sign at 180°."""
    try:
        delta = abs(a - b)
        if delta != 180 and not isinstance(delta, Decimal):
            return delta > 180
    except (TypeError, ArithmeticError):
        pass
    # Float subtraction can round to 180. Decimal uses the active context.
    return abs(Fraction(a) - Fraction(b)) > 180


def spans_hemispheres(ring: LineCoordinates) -> bool:
    if ring[0][0] >= 0:
        return min(map(_longitude, ring)) < 0
    return max(map(_longitude, ring)) > 0


class LongitudeCoverage(NamedTuple):
    winding: int
    full: bool


def longitude_coverage(ring: LineCoordinates) -> LongitudeCoverage:
    """Compute the signed winding and extent of the continuous longitude lift."""
    if not spans_hemispheres(ring):
        return LongitudeCoverage(0, False)

    turns = 0
    west = east = (0, ring[0][0])
    for a, b in pairwise(ring):
        if crosses_seam(a[0], b[0]):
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
        return LongitudeCoverage(0, False)
    return LongitudeCoverage(turns, full)
