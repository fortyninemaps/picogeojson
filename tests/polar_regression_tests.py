from decimal import Decimal
from itertools import pairwise, product
import json
import unittest

import picogeojson as pico
import picogeojson.bbox as bbox


def explicit_band(south, north):
    """Trace both parallels explicitly, with no edge longer than 120°."""
    return [(-180, south), (-60, south), (60, south), (180, south),
            (180, north), (60, north), (-60, north), (-180, north)]


def signed_area(ring):
    return sum(x * v - y * u for (x, y), (u, v) in pairwise(ring)) / 2


class PolarRegressionTests(unittest.TestCase):
    def test_vertical_seam_edge_survives_changes_of_strip_and_start(self):
        for first, last in product((-180, 180), repeat=2):
            shell = [(170, 0, 0), (-170, 0, 20), (-170, 10, 30),
                     (first, 10, 20), (last, 20, 30), (170, 20, 20)]
            for i in range(len(shell)):
                with self.subTest(first=first, last=last, start=i):
                    source = pico.Polygon([shell[i:] + shell[:i]])
                    wire = pico.tostring(source)
                    parts = json.loads(wire)["coordinates"]
                    areas = [signed_area([p[:2] for p in ring]) for (ring,) in parts]
                    self.assertEqual(sorted(areas), [100, 200])
                    seam = {tuple(p) for (ring,) in parts for p in ring if abs(p[0]) == 180}
                    self.assertEqual(seam, {(180, 0, 10), (-180, 0, 10), (180, 10, 20),
                                            (-180, 10, 20), (180, 20, 30)})
                    self.assertEqual(pico.tostring(pico.fromstring(wire).raw), wire)

    def test_touching_band_shores_share_the_interpolated_height(self):
        lower = [(-120, 50, 2), (0, 50, 4), (120, 45, 6)]
        upper = [(-120, 80), (120, 80), (-60, 50)]
        # The latitude ranges touch at exactly one parallel. The contact is
        # in the interior of an elevated edge, so both cycles need its height.
        wire = pico.tostring(pico.Polygon([lower, upper]))
        left, right = json.loads(wire)["coordinates"]
        for (boundary,) in (left, right):
            self.assertIn([-60, 50, 3], boundary)
        self.assertEqual(pico.tostring(pico.fromstring(wire).raw), wire)

    def test_fixed_contacts_in_the_last_fraction_of_a_degree(self):
        # The intersection at latitude 1/3 needs rounding. Even an uncut
        # neighbor very close to either seam can constrain that choice.
        distant = [(0, 0), (1, 0), (0, 1)]
        for sign in (-1, 1):
            crossing = [(sign*179.5, 0, 10), (-sign*179, 1, 40),
                        (-sign*179, 4, 40), (sign*179.5, 4, 10)]
            x = sign*179.875
            touching = [(x, .25, 100), (sign*179.75, -1, 100), (sign*179.95, -1, 100)]
            for rings in ([crossing, distant, touching], [touching, distant, crossing]):
                with self.subTest(sign=sign, crossing_first=rings[0] is crossing):
                    source = pico.MultiPolygon([[ring] for ring in rings])
                    wire = pico.tostring(source)
                    parts = json.loads(wire)["coordinates"]
                    heights = [p[2] for (ring,) in parts for p in ring[:-1] if p[:2] == [x, .25]]
                    self.assertEqual(sorted(heights), [17.5, 100])
                    self.assertEqual(pico.tostring(pico.fromstring(wire).raw), wire)

    def test_ring_lists_are_independent_and_planar_after_writing(self):
        shell = [(10, 0), (20, 0), (20, 10), (10, 10)]
        hole = [(13, 4), (14, 5), (15, 4)]
        for obj in (pico.Polygon([shell, hole]), pico.MultiPolygon([[shell, hole]])):
            rings = obj.coordinates if isinstance(obj, pico.Polygon) else obj.coordinates[0]
            for ring in rings:
                ring.reverse()
            result = pico.todict(obj)["coordinates"]
            exterior, interior = result if isinstance(obj, pico.Polygon) else result[0]
            self.assertGreater(signed_area(exterior), 0)
            self.assertLess(signed_area(interior), 0)
            exterior.clear()
            interior.clear()
            self.assertEqual(rings, [(ring + ring[:1])[::-1] for ring in (shell, hole)])

    def test_generated_caps_and_bands_preserve_integrated_area(self):
        # These are graphs over longitude. Sum trapezoids on the continuous
        # interval to obtain the area independently of the cutter.
        xs = [-150, -40, 70, 150]
        upper = [75, 60, 75, 85]
        for lower in product((-70, 20), repeat=len(xs)):
            for ceiling in (upper, [90]*len(xs)):
                heights = [v - u for u, v in zip(lower, ceiling)]
                area = sum((b-a)*(u+v)/2 for (a, b), (u, v) in
                           zip(pairwise(xs + [xs[0]+360]), pairwise(heights + heights[:1])))
                rings = [list(zip(xs, lower))]
                if ceiling == upper:
                    rings.append(list(zip(xs, upper))[::-1])
                with self.subTest(lower=lower, ceiling=ceiling):
                    obj = pico.Polygon(rings)
                    wire = pico.tostring(obj, write_bbox=False)
                    data = json.loads(wire)
                    self.assertEqual(data["type"], "Polygon")
                    self.assertAlmostEqual(sum(map(signed_area, data["coordinates"])), area)
                    self.assertEqual(pico.tostring(pico.fromstring(wire).raw, write_bbox=False), wire)

    def test_rounded_line_keeps_its_longitude_path(self):
        for coords, options in (
            ([(-0.00999, 0), (179.98999, 0)], dict(precision=2)),
            ([(Decimal("-0.01"), 0), (Decimal("179.99"), 0)], {}),
        ):
            for obj in (pico.LineString(coords), pico.MultiLineString([coords])):
                with self.subTest(coords=coords, geometry=type(obj).__name__):
                    first = pico.tostring(obj, **options)
                    second = pico.tostring(pico.fromstring(first).raw, **options)
                    self.assertEqual(json.loads(first), json.loads(second))
                    self.assertEqual(json.loads(first)["bbox"], [-0.01, 0, 179.99, 0])

    def test_uncut_bbox_contains_the_whole_band(self):
        shell = [(-180, 0), (-60, 0), (60, 0), (180, 0),
                 (180, 60), (60, 60), (-60, 60), (-180, 60)]
        hole = [(0, 10), (-120, 20), (120, 20)]
        result = pico.todict(pico.Polygon([shell, hole]), antimeridian_cutting=False)
        self.assertEqual(result["bbox"], [-180, 0, 180, 60])

    def test_one_subdivided_parallel_selects_a_pole(self):
        # A direct step between the seam aliases contributes zero longitude.
        # The other parallel makes a complete turn in its supplied direction.
        south = [(-180, 0), (180, 0), (180, 10), (0, 10), (-180, 10)]
        north = [(-180, 0), (0, 0), (180, 0), (180, 10), (-180, 10)]
        for ring, bounds in ((south, [-180, -90, 180, 10]), (north, [-180, 0, 180, 90])):
            for start in range(len(ring)):
                vertices = ring[start:] + ring[:start]
                with self.subTest(bounds=bounds, start=start):
                    source = pico.Polygon([vertices])
                    self.assertEqual(bbox.geom_bbox(source), bounds)
                    for cut in (None, True, False):
                        self.assertEqual(pico.todict(source, antimeridian_cutting=cut)["bbox"], bounds)
                    result = pico.antimeridian.antimeridian_cut(source)
                    self.assertEqual(signed_area(result.coordinates[0]), 360 * (bounds[3] - bounds[1]))
                    self.assertEqual(pico.antimeridian.antimeridian_cut(result), result)
                    for precision in (None, 2):
                        wire = pico.tostring(source, precision=precision, write_bbox=False)
                        reread = pico.fromstring(wire).raw
                        self.assertEqual(bbox.geom_bbox(reread), bounds)
                        self.assertEqual(pico.tostring(reread, precision=precision, write_bbox=False), wire)

    def test_reversing_a_one_turn_ring_selects_the_complement(self):
        ring = [(-180, 0), (180, 0), (180, 10), (0, 10), (-180, 10)]
        for vertices, bounds in ((ring, [-180, -90, 180, 10]), (ring[::-1], [-180, 10, 180, 90])):
            data = {"type": "Polygon", "coordinates": [vertices + vertices[:1]],
                    "bbox": [-180, 0, 180, 10]}
            result = pico.todict(pico.fromdict(data).raw)
            self.assertEqual(result["bbox"], bounds)
            self.assertEqual(signed_area(result["coordinates"][0]), 360 * (bounds[3] - bounds[1]))

    def test_one_turn_edges_apply_to_shells_and_holes(self):
        south = [(-180, 0), (180, 0), (180, 10), (0, 10), (-180, 10)]
        north = [(-180, 0), (0, 0), (180, 0), (180, 10), (-180, 10)]
        crossing = [(175, 3), (175, 7), (-175, 7), (-175, 3)]
        for ring, bounds in ((south, [-180, -90, 180, 10]), (north, [-180, 0, 180, 90])):
            # As a hole, the same directed boundary removes the opposite cap.
            for rings in ([ring, crossing], [explicit_band(-90, 90), ring, crossing]):
                with self.subTest(bounds=bounds, rings=rings):
                    source = pico.MultiPolygon([rings])
                    self.assertEqual(bbox.geom_bbox(source), bounds)
                    wire = pico.tostring(source)
                    data = json.loads(wire)
                    self.assertEqual(data["bbox"], bounds)
                    (boundary,), = data["coordinates"]
                    self.assertEqual(signed_area(boundary), 360 * (bounds[3] - bounds[1]) - 40)
                    self.assertEqual(pico.tostring(pico.fromstring(wire).raw), wire)

    def test_irregular_band_needs_intermediate_positions_on_both_edges(self):
        upper = [(180, 10), (60, 10), (0, 10.01), (-60, 10), (-180, 10)]
        cap = pico.Polygon([[(-180, 0), (180, 0), *upper]])
        self.assertEqual(pico.todict(cap)["bbox"], [-180, -90, 180, 10.01])
        ring = [(-180, 0), (0, 0), (180, 0), *upper, (-180, 0)]
        result = pico.todict(pico.Polygon([ring]))
        self.assertEqual(result["bbox"], [-180, 0, 180, 10.01])
        self.assertAlmostEqual(signed_area(result["coordinates"][0]), signed_area(ring))

    def test_band_hole_sharing_a_flat_cap_rim(self):
        for pole, bounds in ((-1, [-180, -90, 180, 5]), (1, [-180, 15, 180, 90])):
            cap = [(0, 10), (120 * pole, 10), (-120 * pole, 10)]
            hole = explicit_band(10, 10 + 5 * pole)
            with self.subTest(pole=pole):
                source = pico.Polygon([cap, hole])
                self.assertEqual(bbox.geom_bbox(source), bounds)
                wire = pico.tostring(source)
                data = json.loads(wire)
                self.assertEqual(data["bbox"], bounds)
                boundary, = data["coordinates"]
                self.assertEqual(signed_area(boundary), 360 * (bounds[3] - bounds[1]))
                self.assertEqual(pico.tostring(pico.fromstring(wire).raw), wire)

    def test_a_frame_cannot_silently_lose_all_area_on_float_conversion(self):
        south, north = Decimal("89.9999999999999999"), 90
        ring = explicit_band(south, north)
        with self.assertRaisesRegex(ValueError, "floating-point precision"):
            pico.tostring(pico.Polygon([ring]))

    def test_two_half_turns_are_stable_under_collinear_subdivision(self):
        for intermediate in ([(90, 75)], []):
            with self.subTest(intermediate=intermediate):
                ring = [(-180, 80), (0, 70), *intermediate, (180, 80), (-180, 80)]
                result = pico.todict(pico.Polygon([ring]))
                self.assertEqual(result["bbox"], [-180, 70, 180, 90])
                self.assertEqual(signed_area(result["coordinates"][0]), 5400)

    def test_cap_with_half_turn_is_normalized_on_first_save(self):
        for y, digits in ((80, None), (80.0001, 2)):
            source = pico.Polygon([[(0, 80), (180, y), (-90, 80)]])
            first = pico.tostring(source, write_bbox=False, precision=digits)
            second = pico.tostring(pico.fromstring(first).raw, write_bbox=False, precision=digits)
            self.assertEqual(json.loads(first), json.loads(second))

    def test_sloping_edge_takes_the_shorter_path(self):
        ring = [(-180, 0), (180, 0), (180, 20), (-120, 10), (-180, 10)]
        triangle = pico.todict(pico.Polygon([ring]))
        self.assertEqual(triangle["bbox"], [-180, 10, -120, 20])
        self.assertEqual(signed_area(triangle["coordinates"][0]), 300)
        cap = [*ring[:3], (30, 15), *ring[3:]]
        self.assertEqual(pico.todict(pico.Polygon([cap]))["bbox"], [-180, -90, 180, 20])
        band = [cap[0], (0, 0), *cap[1:]]
        self.assertEqual(pico.todict(pico.Polygon([band]))["bbox"], [-180, 0, 180, 20])

    def test_both_shores_and_ring_rotations_with_a_crossing_hole(self):
        lower = [(-180, 0), (0, 0), (180, 0)]
        for upper in ([(180, 10), (60, 10), (0, 10.01), (-60, 10), (-180, 10)],
                      [(180, 10), (40, 10), (40, 11), (-40, 11), (-40, 10), (-180, 10)]):
            for sign in (1, -1):
                shell = [(x, sign * y) for x, y in lower + upper]
                hole = [(175, sign), (-175, sign), (-175, 2*sign), (175, 2*sign)]
                expected = abs(signed_area(shell + shell[:1])) - 10
                bounds = [-180, min(y for x, y in shell), 180, max(y for x, y in shell)]
                for i in range(len(shell)):
                    rotated = shell[i:] + shell[:i]
                    for direction in (1, -1):
                        with self.subTest(sign=sign, i=i, direction=direction, upper=upper):
                            source = pico.Polygon([rotated[::direction], hole])
                            data = pico.todict(source)
                            self.assertEqual(data["bbox"], bounds)
                            self.assertEqual(pico.todict(source, antimeridian_cutting=False)["bbox"], bounds)
                            self.assertEqual(data["type"], "Polygon")
                            boundary, = data["coordinates"]
                            self.assertAlmostEqual(signed_area(boundary), expected)
                            wire = pico.tostring(source, write_bbox=False)
                            self.assertEqual(pico.tostring(pico.fromstring(wire).raw, write_bbox=False), wire)

    def test_seam_alias_does_not_select_a_literal_band(self):
        vertices = [(-180, 80), (0, 70), (180, 80)]
        for i in range(3):
            ring = vertices[i:] + vertices[:i]
            for direction, area in ((1, 5400), (-1, 64800 - 5400)):
                source = pico.Polygon([ring[::direction]])
                out = pico.todict(source)
                self.assertEqual(signed_area(out["coordinates"][0]), area)

    def test_half_turn_frame_preserves_heights_and_member_order(self):
        cap = [(0, 80, 0), (180, 80, 30), (-90, 80, 15)]
        local = [(0, 0), (1, 0), (0, 1)]
        geometry = pico.MultiPolygon([[cap], [local]])
        wire = pico.tostring(geometry, write_bbox=False)
        first, second = json.loads(wire)["coordinates"]
        self.assertIn([0, 80, 0], first[0])
        self.assertIn([180, 80, 30], first[0])
        self.assertIn([-180, 80, 30], first[0])
        self.assertEqual(second[0][0], [0, 0])
        self.assertEqual(pico.tostring(pico.fromstring(wire).raw, write_bbox=False), wire)

    def test_uncut_polygon_away_from_the_antimeridian_keeps_decimal_precision(self):
        north = Decimal("1.00000000000000001")
        polygon = pico.Polygon([[(-1, 1), (1, 1), (1, north), (-1, north)]])
        self.assertEqual(pico.todict(polygon)["coordinates"], polygon.coordinates)

    def test_thin_decimal_frames_are_checked_without_subdivision(self):
        south, north = Decimal("10.0000000000000001"), Decimal("10.0000000000000002")
        band = [(-180, south), (-60, south), (60, south), (180, south),
                (180, north), (60, north), (-60, north), (-180, north)]
        for geom in (pico.Polygon([band]), pico.MultiPolygon([[band]])):
            with self.assertRaisesRegex(ValueError, "floating-point precision"):
                pico.todict(geom)

    def test_decimal_gap_between_two_wide_bands_must_survive_conversion(self):
        near = Decimal("10.0000000000000001")
        lower = explicit_band(0, 10)
        upper = explicit_band(near, 20)
        for ring in (lower, upper):
            self.assertEqual(pico.todict(pico.Polygon([ring]))["type"], "Polygon")
        with self.assertRaisesRegex(ValueError, "floating-point precision"):
            pico.tostring(pico.MultiPolygon([[lower], [upper]]))

    def test_line_subdivision_preserves_slope_height_and_direction(self):
        for a, b, options in (
            ((Decimal("-.01"), 0, 0), (Decimal("179.99"), 4, 10), {}),
            ((-.00999, 0, 0), (179.98999, 4, 10), {"precision": 2}),
        ):
            for path in ([a, b], [b, a]):
                line = pico.LineString(path)
                first = pico.tostring(line, **options)
                self.assertEqual(json.loads(first)["coordinates"][1], [89.99, 2, 5])
                self.assertEqual(pico.tostring(pico.fromstring(first).raw, **options), first)
                raw = pico.todict(line, antimeridian_cutting=False, **options)
                self.assertEqual(len(raw["coordinates"]), 2)
                self.assertEqual(line.coordinates, path)

    def test_projected_lines_do_not_gain_intermediate_longitudes(self):
        projected = {"type": "name", "properties": {"name": "EPSG:3857"}}
        line = pico.LineString([(-.00999, 0), (179.98999, 1)])
        data = pico.todict(pico.Feature(line, {}, crs=projected), precision=2, write_crs=False)
        self.assertEqual(data["geometry"]["coordinates"], [[-.01, 0], [179.99, 1]])

    def test_rounded_line_requires_room_on_the_grid(self):
        line = pico.LineString([(-.00999, 0), (179.98999, 0.01)])
        with self.assertRaisesRegex(ValueError, "cannot be subdivided"):
            pico.tostring(line, precision=2)

    def test_uncut_band_cannot_lose_either_side_to_a_wide_hole(self):
        shell = explicit_band(0, 60)
        hole = [(0, 10), (-120, 20), (120, 20)]
        for ring in (hole, hole[::-1]):
            poly = pico.MultiPolygon([[shell, ring]])
            obj = pico.FeatureCollection([pico.Feature(poly, {})])
            self.assertEqual(pico.todict(obj, antimeridian_cutting=False)["bbox"], [-180, 0, 180, 60])
            with self.assertRaisesRegex(ValueError, "shell enclosing that pole"):
                pico.todict(obj)

    def test_rounded_winding_is_correct_for_both_shell_and_hole(self):
        triangle = [(.49, .49), (1.49, .51), (2.49, 1.49)]
        shell = [(-1, -1), (4, -1), (4, 4), (-1, 4)]
        for cut in (True, False):
            for rings in ([triangle], [shell, triangle]):
                result = pico.todict(pico.Polygon(rings), precision=0, antimeridian_cutting=cut)
                self.assertGreater(signed_area(result["coordinates"][0]), 0)
                if len(rings) == 2:
                    self.assertLess(signed_area(result["coordinates"][1]), 0)

    def test_rounded_hole_can_consume_an_entire_polygon(self):
        shell = [(.04, .04), (1.04, .04), (1.04, 1.04), (.04, 1.04)]
        hole = [(.1, .1), (.1, .9), (.9, .9), (.9, .1)]
        remaining = [(10, 0), (11, 0), (10, 1)]
        polygon = pico.Polygon([shell, hole])
        self.assertEqual(pico.todict(polygon, precision=0),
                         {"type": "GeometryCollection", "geometries": []})
        multi = pico.MultiPolygon([[shell, hole], [remaining]])
        self.assertEqual(pico.todict(multi, precision=0)["bbox"], [10, 0, 11, 1])

    def test_fiji_bounds_wrap_across_the_date_line(self):
        points = [(177, -20), (-178, -16)]
        expected = [177, -20, -178, -16]
        features = [pico.Feature(pico.Point(p), {}) for p in points]
        for obj in (pico.MultiPoint(points), pico.FeatureCollection(features),
                    pico.GeometryCollection([pico.Point(p) for p in points])):
            for cut in (False, True):
                data = pico.todict(obj, antimeridian_cutting=cut)
                self.assertEqual(data["bbox"], expected)
                self.assertEqual(bbox.geojson_bbox(data), expected)
        self.assertEqual(bbox.feature_collection_bbox(pico.FeatureCollection(features)), expected)

    def test_longitude_intervals_survive_nested_collections(self):
        islands = pico.GeometryCollection([pico.Point((170, 1, 12)), pico.Point((-170, 2))])
        # The connected central path occupies the large gap between islands.
        path = pico.LineString([(-160, 3, -4), (0, 4), (140, 5)])
        for members in ([islands, path], [path, islands]):
            coll = pico.GeometryCollection(members)
            expected = [170, 1, -4, 140, 5, 12]
            self.assertEqual(bbox.geom_bbox(coll), expected)
            self.assertEqual(pico.todict(coll)["bbox"], expected)
        self.assertEqual(pico.todict(path)["bbox"], [-160, 3, -4, 140, 5, -4])

    def test_mixed_and_projected_bounds_do_not_wrap(self):
        crs = {"type": "name", "properties": {"name": "EPSG:3857"}}
        points = [pico.Point((177, -20)), pico.Point((-178, -16))]
        for coll in (pico.GeometryCollection(points, crs),
                     pico.GeometryCollection([points[0], pico.Point((-178, -16), crs)])):
            expected = [-178, -20, 177, -16]
            self.assertEqual(bbox.geom_bbox(coll), expected)
            self.assertEqual(pico.todict(coll, write_crs=False)["bbox"], expected)

    def test_wrap_uses_rounded_coordinates_and_ignores_collapsed_polygons(self):
        ring = [(0, 1), (.001, 1), (0, 1.001)]
        coll = pico.FeatureCollection([
            pico.Feature(pico.Polygon([ring]), {}),
            pico.Feature(pico.Point((176.999, -20)), {}),
            pico.Feature(pico.Point((-178.001, -16)), {}),
            pico.Feature(None, None),
        ])
        for cut in (True, False):
            result = pico.todict(coll, precision=1, antimeridian_cutting=cut)
            self.assertEqual(result["bbox"], [177, -20, -178, -16])

    def test_shorter_route_is_disambiguated_by_an_intermediate_vertex(self):
        wide = [(-100, 0), (100, 0), (100, 10), (-100, 10)]
        through_zero = [wide[0], (0, 0), *wide[1:3], (0, 10), wide[-1]]
        cut = pico.todict(pico.Polygon([wide]))
        self.assertEqual(cut["type"], "MultiPolygon")
        self.assertEqual(sum(signed_area(ring) for ring, in cut["coordinates"]), 1600)
        for result in (pico.todict(pico.Polygon([through_zero])),
                       pico.todict(pico.Polygon([wide]), antimeridian_cutting=False)):
            self.assertEqual(result["type"], "Polygon")
            self.assertEqual(signed_area(result["coordinates"][0]), 2000)
            self.assertEqual(result["bbox"], [-100, 0, 100, 10])


if __name__ == "__main__":
    unittest.main()
