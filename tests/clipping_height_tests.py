import json
from fractions import Fraction
from math import inf, nextafter, ulp
import unittest

import picogeojson as pico
from picogeojson.clipping_precision import place_seam_latitudes


class ClippingHeightTests(unittest.TestCase):
    def test_explicit_and_interpolated_contact_heights_agree(self):
        for explicit in (False, True):
            shell = [(160, 0, 10), (-160, 0, 50), (-160, 20, 50)]
            if explicit:
                shell.append((170, 20, 20))
            shell.append((160, 20, 10))
            for contact in ((170, 20), (170, 20, 20), (170, 20, 21)):
                hole = [contact, (-170, 14), (174, 10)]
                source = pico.Polygon([shell, hole])
                with self.subTest(explicit=explicit, contact=contact):
                    if contact == (170, 20, 21):
                        with self.assertRaisesRegex(ValueError, "conflicting polygon ordinates"):
                            pico.todict(source)
                    else:
                        data = pico.todict(source)
                        self.assertEqual(data["type"], "MultiPolygon")
                        self.assertEqual(len(data["coordinates"]), 3)
                        contacts = [point for polygon in data["coordinates"] for ring in polygon
                                    for point in ring if point[:2] == (170, 20)]
                        self.assertEqual(contacts, [(170, 20, 20)] * 2)

    def test_frame_interpolates_height_where_a_local_hole_meets_the_seam(self):
        shell = [(-180, 0, 0), (0, 0, 0), (180, 0, 0),
                 (180, 20, 20), (0, 20, 20), (-180, 20, 20)]
        hole = [(170, 4), (170, 8), (180, 8), (180, 4)]
        for height in (None, 101):
            vertices = hole if height is None else [(*point, height) for point in hole]
            source = pico.Polygon([shell, vertices])
            with self.subTest(height=height):
                data = pico.todict(source)
                self.assertEqual(data["type"], "Polygon")
                boundary, = data["coordinates"]
                for x in (-180, 180):
                    for y in (4, 8):
                        self.assertIn((x, y, y if height is None else height), boundary)
                wire = pico.tostring(source, write_bbox=False)
                self.assertEqual(pico.tostring(pico.fromstring(wire).raw, write_bbox=False), wire)


class SeamEventPlacementTests(unittest.TestCase):
    def test_refining_a_shared_contact_leaves_the_input_ring_intact(self):
        seam_y = Fraction(1, 3)
        contact = (175, seam_y / 2)
        shore = [(170, 0), (180, seam_y), (180, 2), (170, 0)]
        neighbour = [contact, (174, 0), (175, 0), contact]
        polygons = [[[tuple(map(Fraction, p)) for p in ring]] for ring in (shore, neighbour)]

        refined, _ = place_seam_latitudes(polygons, pinned=())
        self.assertEqual(refined[0][0], [shore[0], contact, *shore[1:]])
        self.assertEqual(polygons, [[shore], [neighbour]])

    def test_generated_crossing_can_move_past_its_exact_float(self):
        u = ulp(1.)
        strip = [(170, 1), (-170, 1 + u), (170, 1 + u), (170, 1)]
        pinned = [(180, 1), (175, 0), (180, 0), (180, 1)]
        touching = [(175, 1 + u), (176, 2), (174, 2), (175, 1 + u)]
        for neighbors in ([pinned], [pinned, touching]):
            source = pico.MultiPolygon([[ring] for ring in [strip, *neighbors]])
            with self.subTest(neighbors=neighbors):
                wire = pico.tostring(source, write_bbox=False)
                cut = json.loads(wire)["coordinates"]
                for seam in (-180, 180):
                    levels = {y for (ring,) in cut[:2] for x, y in ring if x == seam}
                    self.assertEqual(levels, {1 + u, 1 + 2*u})
                self.assertIn([180, 1], cut[2][0])
                if len(neighbors) == 2:
                    self.assertTrue(any([175, 1 + u] in ring for (ring,) in cut[:2]))
                self.assertEqual(pico.tostring(pico.fromstring(wire).raw, write_bbox=False), wire)

    def test_pole_stays_fixed_when_generated_crossings_need_space(self):
        above = nextafter(-90., inf)
        source = pico.Polygon([[(170, -90), (-170, above), (170, above)]])
        wire = pico.tostring(source, write_bbox=False)
        cut = json.loads(wire)["coordinates"]
        for seam in (-180, 180):
            levels = {y for (ring,) in cut for x, y in ring if x == seam}
            self.assertEqual(levels, {above, nextafter(above, inf)})
        self.assertTrue(any([170, -90] in ring for (ring,) in cut))
        self.assertEqual(pico.tostring(pico.fromstring(wire).raw, write_bbox=False), wire)
