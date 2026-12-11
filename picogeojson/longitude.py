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


class LongitudeFrame(NamedTuple):
    """A band with two seam sides. A varying shore has no limiting parallel."""

    south: float | None
    north: float | None

    @classmethod
    def from_ring(cls, ring: LineCoordinates) -> "LongitudeFrame | None":
        """Recognize a literal band even if one shore is irregular."""
        if -180 not in map(_longitude, ring):
            return None
        # Each shore leaves one seam side and arrives at the other. Walk
        # cyclically so a different first vertex yields the same two shores.
        starts = [i for i, (a, b) in enumerate(pairwise(ring))
                  if a[0] in (-180, 180) and a[0] != b[0]]
        if (len(starts) != 2 or ring[starts[0]][0] == ring[starts[1]][0]
                or tuple(ring[0][:2]) != tuple(ring[-1][:2])
                or any(not (-180 <= p[0] <= 180 and -90 <= p[1] <= 90) for p in ring)):
            return None

        i, j = starts
        shores: dict[bool, float | None] = {}
        for path in (ring[i:j+1], [*ring[j:-1], *ring[:i+1]]):
            side, end_y = path[-1][:2]
            corner = next(k for k, p in enumerate(path) if p[0] == side)
            arrival = path[corner][1]
            rising = end_y > arrival
            # A shared pair of +/-180 aliases alone does not form a side.
            if arrival == end_y or rising in shores:
                return None
            if any(a[1] != b[1] and (b[1] > a[1]) != rising
                   for a, b in pairwise(path[corner:])):
                return None
            parallel = all(a[1] == b[1] and (a[0] == b[0] or (b[0] > a[0]) == (side == 180))
                           for a, b in pairwise(path[:corner+1]))
            shores[rising] = arrival if parallel else None
        south, north = shores[True], shores[False]
        if south is None and north is None:
            return None
        if south is not None and north is not None and south >= north:
            return None
        return cls(south, north)

    @classmethod
    def for_pole(cls, winding: int) -> "LongitudeFrame":
        return cls(-90 if winding == -1 else None, 90 if winding == 1 else None)


class LongitudeCoverage(NamedTuple):
    winding: int
    full: bool
    frame: LongitudeFrame | None = None

    @property
    def limits(self) -> LongitudeFrame:
        if self.frame is not None:
            return self.frame
        return LongitudeFrame.for_pole(self.winding)


def longitude_coverage(ring: LineCoordinates) -> LongitudeCoverage:
    """Compute the signed winding and extent of the continuous longitude lift."""
    if not spans_hemispheres(ring):
        return LongitudeCoverage(0, False)
    frame = LongitudeFrame.from_ring(ring)
    if frame is not None:
        return LongitudeCoverage(0, True, frame)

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
