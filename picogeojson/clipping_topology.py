"""Exact point queries on the planar boundary of a clipped polygon."""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from fractions import Fraction
from operator import itemgetter

XY = tuple[Fraction, Fraction]
Edge = tuple[XY, XY]
ExactPosition = tuple[Fraction, ...]
ExactRing = list[ExactPosition]
ExactPolygon = list[ExactRing]


def position_at_node(a: ExactPosition, b: ExactPosition, xy: XY) -> ExactPosition:
    """Interpolate common ordinates at a point on an edge."""
    if len(a) == 2 or len(b) == 2:
        return xy
    axis = 0 if a[0] != b[0] else 1
    fraction = (xy[axis] - a[axis]) / (b[axis] - a[axis])
    return (*xy, *(start + (end - start) * fraction for start, end in zip(a[2:], b[2:])))


class VertexIndex:
    """Find vertices in a closed box by scanning the less populated axis."""

    def __init__(self, vertices: Iterable[XY]) -> None:
        points = set(vertices)
        self.by_x = sorted(points)
        self.by_y = sorted(points, key=itemgetter(1))
        self.x = [x for x, _ in self.by_x]
        self.y = [y for _, y in self.by_y]

    def query(self, west: Fraction, south: Fraction, east: Fraction, north: Fraction) -> Iterator[XY]:
        x_start, x_stop = bisect_left(self.x, west), bisect_right(self.x, east)
        y_start, y_stop = bisect_left(self.y, south), bisect_right(self.y, north)
        if x_stop - x_start <= y_stop - y_start:
            for index in range(x_start, x_stop):
                point = self.by_x[index]
                if south <= point[1] <= north:
                    yield point
        else:
            for index in range(y_start, y_stop):
                point = self.by_y[index]
                if west <= point[0] <= east:
                    yield point

    def on_segment(self, a: XY, b: XY) -> list[XY]:
        """Return interior contact vertices in traversal order."""
        west, east = sorted((a[0], b[0]))
        south, north = sorted((a[1], b[1]))
        dx, dy = b[0] - a[0], b[1] - a[1]
        return sorted((p for p in self.query(west, south, east, north)
                       if p != a and p != b and (p[0] - a[0]) * dy == (p[1] - a[1]) * dx),
                      reverse=b < a)


def node_contacts(edges: list[Edge], source_rings: dict[Edge, int],
                  on_split: Callable[[Edge, XY], None] | None = None) -> list[Edge]:
    """Split edges at touching vertices so every incident ray participates in tracing."""
    vertices: defaultdict[int, set[XY]] = defaultdict(set)
    for edge, owner in source_rings.items():
        vertices[owner].update(edge)
    if len(vertices) < 2:
        return edges
    if len(vertices) == 2:
        # The two shores of a polar band often occupy disjoint latitude
        # ranges. Equality still allows a contact on the common parallel.
        first, second = vertices.values()
        latitude = itemgetter(1)
        if (max(map(latitude, first)) < min(map(latitude, second))
                or max(map(latitude, second)) < min(map(latitude, first))):
            return edges
    # Each source ring is simple. For a large shell and a few small
    # holes, the shell only needs to query the small set of hole vertices.
    largest = max(vertices, key=lambda key: len(vertices[key]))
    others = VertexIndex(p for owner, points in vertices.items() if owner != largest for p in points)
    other_index = (VertexIndex(vertices[largest]) if len(vertices) == 2
                   else VertexIndex(p for points in vertices.values() for p in points))
    result = []
    for edge in edges:
        if edge not in source_rings:
            # The boundary sweep has already split each seam and parallel.
            result.append(edge)
            continue
        index = others if source_rings[edge] == largest else other_index
        a, b = edge
        start = a
        for contact in index.on_segment(a, b):
            if on_split is not None:
                on_split(edge, contact)
            result.append((start, contact))
            start = contact
        result.append((start, b))
    return result
