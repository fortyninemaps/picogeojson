import unittest
from decimal import Decimal, localcontext
from fractions import Fraction
from math import ulp

import picogeojson as pico


class NearlyCollinearRingTests(unittest.TestCase):
    def test_public_round_trip_keeps_thin_triangle_counterclockwise(self):
        # (1 + u)**2 - (1 + 2*u) is positive, even when the float products tie.
        u = 2**-52
        ring = [[0, 0], [1 + u, 1 + 2*u], [1, 1 + u], [0, 0]]
        for source in (ring, ring[::-1]):
            polygon = pico.Polygon([source])
            self.assertEqual(pico.todict(polygon)["coordinates"], [ring])
            wire = pico.tostring(polygon)
            self.assertEqual(pico.tostring(pico.fromstring(wire).raw), wire)

    def test_orientation_even_when_products_underflow(self):
        tiny = 2**-600
        ring = [(0, 0), (2*tiny, tiny), (tiny, tiny), (0, 0)]
        self.assertTrue(pico.orientation.is_counterclockwise(ring))
        self.assertFalse(pico.orientation.is_counterclockwise(ring[::-1]))

    def test_decimal_orientation_is_independent_of_context_precision(self):
        ring = [(0, 0), (Decimal("1.01"), Decimal("1.02")), (1, Decimal("1.01")), (0, 0)]
        with localcontext() as context:
            context.prec = 2
            self.assertTrue(pico.orientation.is_counterclockwise(ring))
            self.assertFalse(pico.orientation.is_counterclockwise(ring[::-1]))


class SeamRoundingTests(unittest.TestCase):
    def test_rounding_an_interior_decimal_cannot_move_a_hole_onto_its_shell(self):
        shell = [(170, 0), (-170, 0), (-170, 1), (170, 1)]
        hole = [(175, Decimal("0.999999999999999999999")), (174, 0.5), (176, 0.5)]
        with self.assertRaisesRegex(ValueError, "cannot preserve polygon topology at floating-point precision"):
            pico.tostring(pico.Polygon([shell, hole]))

    def test_cut_member_checks_rounding_of_an_uncut_neighbor(self):
        shell = [(170, 0), (-170, 0), (-170, 1), (170, 1)]
        neighbor = [(175, Decimal("1.000000000000000000001")), (176, 2), (174, 2)]
        with self.assertRaisesRegex(ValueError, "cannot preserve polygon topology at floating-point precision"):
            pico.tostring(pico.MultiPolygon([[shell], [neighbor]]))

    def test_rounding_cannot_pinch_the_shore_against_another_vertex(self):
        above = 64 + ulp(64.)
        shell = [(170, 64), (-170, above), (-170, 63), (180, 63), (175, 64), (174, 63)]
        source = pico.Polygon([shell])
        wire = pico.tostring(source)
        parts = pico.fromstring(wire).raw.coordinates
        for seam in (-180, 180):
            levels = {p[1] for (ring,) in parts for p in ring if p[0] == seam}
            self.assertEqual(levels, {63, above})
        self.assertEqual(pico.tostring(pico.fromstring(wire).raw), wire)

    def test_rounded_shores_keep_their_order_between_vertices(self):
        u = 2**-52
        shell = [(170, 1 - 5*u), (178, 1 + 2*u), (-170, 1 - 5*u),
                 (-170, 1 + 4*u), (170, 1 + u)]
        parts = pico.todict(pico.Polygon([shell]))["coordinates"]
        for seam in (-180, 180):
            levels = {p[1] for (ring,) in parts for p in ring if p[0] == seam}
            self.assertEqual(max(levels), 1 + 3*u)

    def test_adjacent_fixed_seam_latitudes_leave_no_place_for_an_intersection(self):
        low, high = 64., 64. + ulp(64.)
        shell = [(170, 60), (-170, 60), (-170, 70), (170, 70)]
        upper = [(179, low), (-179, high), (180, high), (179, high)]
        lower = [(180, low), (179, 63), (179.5, 63)]
        # Two disjoint holes. The upper one crosses at (low + high)/2
        # and has a supplied seam vertex at high. The lower one has its own
        # supplied seam vertex at low.
        with self.assertRaisesRegex(ValueError, "floating-point precision"):
            pico.todict(pico.Polygon([shell, upper, lower]))

    def test_rounding_preserves_tangency_between_multipolygon_members(self):
        crossing = [(170, 0, 10), (-160, 1, 40), (-160, 4, 40), (170, 4, 10)]
        touching = [(176, -1, 100), (179, -1, 100), (177.5, .25, 100)]
        geometry = pico.MultiPolygon([[crossing], [touching]])
        parts = pico.todict(geometry)["coordinates"]
        heights = sorted(p[2] for (ring,) in parts for p in ring[:-1]
                         if tuple(p[:2]) == (177.5, .25))
        self.assertEqual(heights, [17.5, 100])
        wire = pico.tostring(geometry, write_bbox=False)
        self.assertEqual(pico.tostring(pico.fromstring(wire).raw, write_bbox=False), wire)

    def test_decimal_latitude_at_shared_seam_moves_with_its_neighbor(self):
        u = 2**-52
        a = [(170, 1 - 5*u), (178, 1 + 2*u), (-170, 1 - 5*u),
             (-170, 1 + 4*u), (170, 1 + u)]
        shared = Decimal("1.00000000000000055511151231257827021181583404541015625")
        b = [(180, shared), (180, 1 + 20*u), (179, 1 + 10*u)]
        wire = pico.tostring(pico.MultiPolygon([[a], [b]]), write_bbox=False)
        geometry = pico.fromstring(wire).raw
        first, last = geometry.coordinates[0][0], geometry.coordinates[-1][0]
        self.assertEqual(max(y for x, y in first if x == 180), min(y for x, y in last if x == 180))
        self.assertEqual(pico.tostring(geometry, write_bbox=False), wire)


class DecimalHalfTurnTests(unittest.TestCase):
    def test_touching_triangles_keep_separate_interiors_across_greenwich(self):
        west, east = Decimal("-.01"), Decimal("179.99")
        u = 2**-52
        lower = [(west, 1), (east, 1 + u), (east, 1 + 2*u)]
        upper = [(west, 1), (east, 1 + 3*u), (east, 1 + 4*u)]
        source = pico.MultiPolygon([[lower], [upper]])
        wire = pico.tostring(source, write_bbox=False)
        geometry = pico.fromstring(wire).raw
        levels = [sorted(y for x, y in ring if x == 0) for (ring,) in geometry.coordinates]
        self.assertEqual(list(map(len, levels)), [2, 2])
        self.assertLess(max(levels[0]), min(levels[1]))
        self.assertEqual(pico.tostring(geometry, write_bbox=False), wire)

    def test_greenwich_preserves_two_shores_separated_by_one_ulp(self):
        west, east = Decimal("-.01"), Decimal("179.99")
        u = 2**-52
        shell = [(west, 1 + u), (east, 1 + 2*u), (east, 1 + 3*u), (west, 1 + 2*u)]
        wire = pico.tostring(pico.Polygon([shell]), write_bbox=False)
        geometry = pico.fromstring(wire).raw
        ring, = geometry.coordinates
        self.assertEqual({y for x, y in ring if x == 0}, {1 + u, 1 + 2*u})
        self.assertEqual(pico.tostring(geometry, write_bbox=False), wire)

    def test_subdivision_does_not_cross_the_opposite_shore(self):
        west, x, east = Decimal("-.01"), Decimal("79.99"), Decimal("179.99")
        u = 2**-52
        shell = [(west, 1 - 5*u), (x, 1 + 2*u), (east, 1 - 5*u),
                 (east, 1 + 4*u), (west, 1 + u)]
        wire = pico.tostring(pico.Polygon([shell]), write_bbox=False)
        geometry = pico.fromstring(wire).raw
        ring, = geometry.coordinates
        # The upper edge must still pass strictly above the lower shore's tip.
        longitude = Fraction(float(x))
        heights = [Fraction(a[1]) + (Fraction(b[1]) - Fraction(a[1]))
                   * (longitude - Fraction(a[0])) / (Fraction(b[0]) - Fraction(a[0]))
                   for a, b in zip(ring, ring[1:]) if min(a[0], b[0]) < longitude < max(a[0], b[0])]
        self.assertEqual(len(heights), 1)
        self.assertGreater(heights[0], Fraction(1 + 2*u))
        self.assertEqual(pico.tostring(geometry, write_bbox=False), wire)
