import pickle
import unittest
import weakref

import picogeojson as pico
from picogeojson import validators

class InvalidCoordTests(unittest.TestCase):
    """ Geometries created with nonsensiscal coordinate arrays should raise a
    TypeError.
    """

    def test_bad_point(self):
        with self.assertRaises(TypeError):
            pico.Point(1, 2)

    def test_bad_linestring(self):
        with self.assertRaises(TypeError):
            pico.LineString([1, 2, 3, 4, 5, 6])

        with self.assertRaises(TypeError):
            pico.LineString([[(1, 2), (3, 4), (5, 6)]])

    def test_bad_polygon(self):
        with self.assertRaises(TypeError):
            pico.Polygon([(1, 2), (3, 4), (5, 6)])

    def test_bad_multipoint(self):
        with self.assertRaises(TypeError):
            pico.MultiPoint((1, 2), (3, 4), (5, 6))

    def test_bad_multilinestring(self):
        with self.assertRaises(TypeError):
            pico.MultiLineString([(1, 2), (3, 4), (5, 6)])

    def test_bad_multipolygon(self):
        with self.assertRaises(TypeError):
            pico.MultiPolygon([[(1, 2), (3, 4), (5, 6)]])

    def test_rejects_short_coordinate_arrays(self):
        cases = [
            (pico.Point, [1]),
            (pico.LineString, [(1, 2)]),
            (pico.MultiLineString, [[(1, 2), (3, 4)], [(5, 6)]]),
            (pico.Polygon, [[(0, 0), (1, 1), (0, 0)]]),
        ]
        for constructor, coordinates in cases:
            with self.subTest(constructor=constructor):
                with self.assertRaisesRegex(ValueError, "at least"):
                    constructor(coordinates)

    def test_rejects_non_numeric_coordinates_at_any_depth(self):
        ring = [(0, 0), (1, 0), (1, 1), (0, 0)]
        cases = [
            (pico.Point, [1, "north"]),
            (pico.Point, [1, True]),
            (pico.MultiPoint, [(1, 2), (3, "north")]),
            (pico.LineString, [(1, 2), "north"]),
            (pico.MultiPolygon, [[ring], [[(0, 0), (1, 0), (1, "north")]]]),
        ]
        for constructor, coordinates in cases:
            with self.subTest(constructor=constructor, coordinates=coordinates):
                with self.assertRaisesRegex(TypeError, "real numbers|coordinate array"):
                    constructor(coordinates)

    def test_rejects_non_finite_coordinates(self):
        for ordinate in (float("nan"), float("inf"), -float("inf")):
            with self.subTest(ordinate=ordinate):
                with self.assertRaisesRegex(ValueError, "coordinate ordinates must be finite"):
                    pico.Point((1, 2, ordinate))

class ClosedRingTests(unittest.TestCase):
    """ Polygon geometries created from open rings should automatically close
    themselves. """

    def assertClosed(self, geom):
        if type(geom).__name__ == "Polygon":
            for ring in geom.coordinates:
                if tuple(ring[0]) != tuple(ring[-1]):
                    self.fail()
        elif type(geom).__name__ == "MultiPolygon":
            for poly in geom.coordinates:
                for ring in poly:
                    if tuple(ring[0]) != tuple(ring[-1]):
                        self.fail()

    def test_check_polygon_ring(self):
        polygon = pico.fromstring("""{"type": "Polygon",
            "coordinates": [[[0, 0], [1, 0], [2, 1]]]}""")
        self.assertClosed(polygon)

    def test_check_polygon_interior_ring(self):
        polygon = pico.fromstring("""{"type": "Polygon",
            "coordinates": [[[0, 0], [1, 0], [2, 1], [0, 0]],
                            [[0.5,0.5], [0.6,0.5], [0.6,0.7]]]}""")
        self.assertClosed(polygon)

    def test_check_multipolygon_ring(self):

        geom = pico.fromstring("""{"type": "MultiPolygon",
            "coordinates": [[[[0, 0], [1, 0], [2, 1]]],
                            [[[-4,-4], [5,-6], [2, 10]]]]}""")
        self.assertClosed(geom)

class GeometryCompatibilityTests(unittest.TestCase):

    def test_converted_geometries_accept_iterators(self):
        line = [(0, 0), (1, 0)]
        ring = [(0, 0), (1, 0), (1, 1)]
        cases = [
            (pico.MultiPoint, line),
            (pico.LineString, line),
            (pico.MultiLineString, [line]),
            (pico.Polygon, [ring]),
            (pico.MultiPolygon, [[ring]]),
        ]
        for constructor, coordinates in cases:
            with self.subTest(constructor=constructor):
                self.assertEqual(constructor(iter(coordinates)), constructor(coordinates))

    def test_comparison_repr_and_match_args(self):
        first = pico.Feature(pico.Point((1, 2)), {}, id=1)
        second = pico.Feature(pico.Point((1, 2)), {}, id=2)
        self.assertLess(first, second)
        self.assertEqual(repr(first), "Feature(geometry=Point(coordinates=(1, 2), crs=None), properties={})")

        class CustomPoint(pico.Point):
            pass

        self.assertEqual(repr(CustomPoint((1, 2))), "CustomPoint(coordinates=(1, 2), crs=None)")

        line = pico.LineString([(1, 2), (3, 4)])
        self.assertEqual(repr(line), "LineString()")
        match line:
            case pico.LineString(coordinates, None):
                self.assertEqual(coordinates, [(1, 2), (3, 4)])
            case _:
                self.fail("LineString did not match its positional fields")

    def test_geometry_fields_remain_mutable_and_weak_referenceable(self):
        point = pico.Point((1, 2))
        ref = weakref.ref(point)
        point.coordinates = [3, 4]
        point.crs = pico.DEFAULTCRS
        self.assertIs(ref(), point)
        self.assertEqual(ref().coordinates, [3, 4])
        self.assertIs(ref().crs, pico.DEFAULTCRS)

    def test_pickle_round_trip_preserves_model_fields(self):
        point = pico.Point((1, 2), pico.DEFAULTCRS)
        point.extra = "transient"
        feature = pico.Feature(point, {"kind": "test"}, 7, pico.DEFAULTCRS)
        collection = pico.FeatureCollection([feature], pico.DEFAULTCRS)
        restored = pickle.loads(pickle.dumps(collection))
        self.assertEqual(restored, collection)
        self.assertEqual(vars(restored.features[0].geometry), {})

    def test_load_legacy_pickle_state(self):
        expected = pico.Point((1, 2), pico.DEFAULTCRS)
        for state in ((expected.coordinates, expected.crs),
                      {"coordinates": expected.coordinates, "crs": expected.crs}):
            with self.subTest(state=state):
                restored = object.__new__(pico.Point)
                restored.__setstate__(state)
                self.assertEqual(restored, expected)

    def test_supplied_bounds_survive_pickle_without_changing_point_comparison(self):
        source = {"type": "Point", "coordinates": [1, 2], "bbox": [0, 0, 3, 4]}
        point = pico.fromdict(source).raw
        restored = pickle.loads(pickle.dumps(point))
        self.assertEqual(restored, pico.Point([1, 2], pico.DEFAULTCRS))
        self.assertEqual(pico.todict(restored), source)

class FuncTests(unittest.TestCase):

    def test_transforms_handle_unlocated_feature(self):
        feature = pico.Feature(None, None, id=7, crs=pico.DEFAULTCRS)

        def unexpected(_):
            self.fail("An unlocated feature has no geometry to transform")

        self.assertEqual(feature.transform(unexpected), feature)
        self.assertEqual(feature.map_geometry(unexpected), feature)
        self.assertEqual(pico.antimeridian.antimeridian_cut(feature), feature)

        result = pico.GeoJSON(feature).map_features(
            lambda member: member.map_properties(lambda _: {"kind": "park"})
        )
        self.assertEqual(result.raw, pico.Feature(None, {"kind": "park"}, id=7, crs=pico.DEFAULTCRS))

        located = pico.Feature(pico.Point((1, 2)), None, id=7, crs=pico.DEFAULTCRS)
        self.assertEqual(located.map_geometry(lambda _: None), feature)

    def test_point_transform(self):
        def shift1(cx):
            return (cx[0]+1, cx[1]+1)
        pt = pico.Point((1, 2)).transform(shift1)
        self.assertEqual(pt.coordinates, (2, 3))

    def test_linestring_transform(self):
        def shift1(cx):
            return (cx[0]+1, cx[1]+1)
        ls = pico.LineString([(1, 2), (-3, 5)]).transform(shift1)
        self.assertEqual(ls.coordinates, [(2, 3), (-2, 6)])

    def test_multipolygon_transform(self):
        def shift1(cx):
            return (cx[0]+1, cx[1]+1)
        ls = pico.MultiPolygon(
                [
                    [[(1, 2), (-3, 5), (0, 0), (1, 2)]],
                    [[(-1, -2), (3, -5), (0, 0), (-1, -2)]],
                ]
        ).transform(shift1)
        self.assertEqual(ls.coordinates,
                [
                    [[(2, 3), (-2, 6), (1, 1), (2, 3)]],
                    [[(0, -1), (4, -4), (1, 1), (0, -1)]],
                ])

    def test_feature_collection_add(self):
        fc0 = pico.FeatureCollection([
            pico.Feature(pico.Point([1,2]), {}),
            pico.Feature(pico.LineString([(0, 1), (1, 3), (2, 2)]), {})
        ])
        fc1 = pico.FeatureCollection([])
        fc2 = pico.FeatureCollection([
            pico.Feature(pico.Polygon([[(0, 0), (0, 2), (1, 1), (0, 0)]]), {}),
            pico.Feature(pico.Point([1,2]), {})
        ])

        aggregate = fc0 + fc1 + fc2
        self.assertEqual(aggregate.features,
                         [pico.Feature(pico.Point([1,2]), {}),
                          pico.Feature(pico.LineString([(0, 1), (1, 3), (2, 2)]), {}),
                          pico.Feature(pico.Polygon([[(0, 0), (0, 2), (1, 1), (0, 0)]]), {}),
                          pico.Feature(pico.Point([1,2]), {})])

    def test_geometrycollection_map(self):
        gc = pico.GeometryCollection([
            pico.Polygon([[(0, 0), (1, 1), (0, 2), (0, 0)]]),
            pico.Polygon([[(0, 0), (2, 2), (0, 4), (0, 0)]]),
            pico.Polygon([[(0, 0), (-1, -1), (0, -2), (0, 0)]])
        ])

        def to_linestring(geometry):
            return pico.LineString(geometry.coordinates[0])

        expected = pico.GeometryCollection([
            pico.LineString([(0, 0), (1, 1), (0, 2), (0, 0)]),
            pico.LineString([(0, 0), (2, 2), (0, 4), (0, 0)]),
            pico.LineString([(0, 0), (-1, -1), (0, -2), (0, 0)])
        ])

        self.assertEqual(gc.map(to_linestring), expected)

    def test_geometrycollection_flatmap(self):
        gc = pico.GeometryCollection([
            pico.MultiPoint([(0, 0), (1, 1), (0, 2), (0, 0)]),
            pico.MultiPoint([(0, 0), (2, 2), (0, 4), (0, 0)])
        ])

        def to_points(geometry):
            return pico.GeometryCollection(
                [pico.Point(xy) for xy in geometry.coordinates]
            )

        expected = pico.GeometryCollection([
            pico.Point((0, 0)), pico.Point((1, 1)), pico.Point((0, 2)), pico.Point((0, 0)),
            pico.Point((0, 0)), pico.Point((2, 2)), pico.Point((0, 4)), pico.Point((0, 0))
        ])

        self.assertEqual(gc.flatmap(to_points), expected)

    def test_geometrycollection_flatmap_retains_mapped_crs(self):
        projected = {"type": "name", "properties": {"name": "EPSG:3857"}}
        line = pico.LineString([(-170, 0), (170, 0)])
        tagged = pico.Point((0, 1), crs=pico.DEFAULTCRS)
        mapped = pico.GeometryCollection([line, tagged], crs=projected)
        gc = pico.GeometryCollection([pico.Point((0, 0))], crs=pico.DEFAULTCRS)

        result = gc.flatmap(lambda _: mapped)
        self.assertEqual(result.crs, gc.crs)
        self.assertEqual(result.geometries[0].crs, projected)
        self.assertIsNone(line.crs)
        self.assertIs(result.geometries[1], tagged)
        self.assertEqual(pico.todict(result)["geometries"][0]["type"], "LineString")

    def test_featurecollection_map(self):
        fc = pico.FeatureCollection([
            pico.Feature(pico.Polygon([[(0, 0), (1, 1), (0, 2), (0, 0)]]), {}),
            pico.Feature(pico.Polygon([[(0, 0), (2, 2), (0, 4), (0, 0)]]), {}),
            pico.Feature(pico.Polygon([[(0, 0), (-1, -1), (0, -2), (0, 0)]]), {})
        ], crs=pico.DEFAULTCRS)

        def to_linestring(feature):
            return pico.Feature(pico.LineString(feature.geometry.coordinates[0]), {"converted": True})

        expected = pico.FeatureCollection([
            pico.Feature(pico.LineString([(0, 0), (1, 1), (0, 2), (0, 0)]), {"converted": True}),
            pico.Feature(pico.LineString([(0, 0), (2, 2), (0, 4), (0, 0)]), {"converted": True}),
            pico.Feature(pico.LineString([(0, 0), (-1, -1), (0, -2), (0, 0)]), {"converted": True})
        ], crs=pico.DEFAULTCRS)

        actual = fc.map(to_linestring)
        self.assertEqual(actual.crs, expected.crs)
        self.assertEqual(actual.features, expected.features)

    def test_featurecollection_flatmap(self):
        fc = pico.FeatureCollection([
            pico.Feature(pico.MultiPoint([(0, 0), (1, 1), (0, 2), (0, 0)]), {"group": 1}),
            pico.Feature(pico.MultiPoint([(0, 0), (2, 2), (0, 4), (0, 0)]), {"group": 2})
        ], crs=pico.DEFAULTCRS)

        def to_points(feature):
            return pico.FeatureCollection(
                [pico.Feature(pico.Point(xy), feature.properties)
                 for xy in feature.geometry.coordinates]
            )

        expected = pico.FeatureCollection([
            pico.Feature(pico.Point((0, 0)), {"group": 1}), pico.Feature(pico.Point((1, 1)), {"group": 1}),
            pico.Feature(pico.Point((0, 2)), {"group": 1}), pico.Feature(pico.Point((0, 0)), {"group": 1}),
            pico.Feature(pico.Point((0, 0)), {"group": 2}), pico.Feature(pico.Point((2, 2)), {"group": 2}),
            pico.Feature(pico.Point((0, 4)), {"group": 2}), pico.Feature(pico.Point((0, 0)), {"group": 2})
        ], crs=pico.DEFAULTCRS)

        actual = fc.flatmap(to_points)
        self.assertEqual(actual.crs, expected.crs)
        self.assertEqual(actual.features, expected.features)

    def test_featurecollection_flatmap_retains_mapped_crs(self):
        projected = {"type": "name", "properties": {"name": "EPSG:3857"}}
        line = pico.LineString([(-170, 0), (170, 0)])
        feature = pico.Feature(line, {}, id=0)
        mapped = pico.FeatureCollection([feature], crs=projected)
        fc = pico.FeatureCollection([pico.Feature(None, None)])

        result = fc.flatmap(lambda _: mapped)
        self.assertEqual(result.features[0].crs, projected)
        self.assertIsNone(feature.crs)
        self.assertIs(result.features[0].geometry, line)
        self.assertEqual(pico.todict(result)["features"][0]["geometry"]["type"], "LineString")

class AfterTests(unittest.TestCase):

    def test_after_point_func(self):
        ptA = pico.Point((1, 2))
        ptB = ptA.after(lambda pt: pico.Point((pt.coordinates[0]+1, pt.coordinates[1]-1)))
        self.assertEqual(ptB, pico.Point((2, 1)))

    def test_after_point_func_predicate(self):
        ptA = pico.Point((1, 2))
        ptB = ptA.after(lambda pt: pico.Point((pt.coordinates[0]+1, pt.coordinates[1]-1)),
                        lambda _: False)
        self.assertEqual(ptB, pico.Point((1, 2)))

    def test_after_collection_func_predicate(self):
        ptA = pico.Point((1, 2))

        coll = pico.GeometryCollection([
            pico.Point((1, 2)),
            pico.Point((4, 1)),
            pico.Point((8, 7)),
            pico.LineString([(0, 0), (0, 1), (1, 2), (2, 2)]),
        ])

        expected = pico.GeometryCollection([
            pico.Point((2, 1)),
            pico.Point((5, 0)),
            pico.Point((9, 6)),
            pico.LineString([(0, 0), (0, 1), (1, 2), (2, 2)]),
        ])

        new = coll.after(lambda pt: pico.Point((pt.coordinates[0]+1, pt.coordinates[1]-1)),
                         cond=lambda g: type(g).__name__ == "Point")

        self.assertEqual(new, expected)

    def test_after_feature_coll_func_predicate(self):
        ptA = pico.Point((1, 2))

        feats = pico.FeatureCollection([
            pico.Feature(
                pico.Point((1, 2)),
                properties={"color": "red"}
            ),
            pico.Feature(
                pico.Point((3, 5)),
                properties={"color": "blue"}
            ),
            pico.Feature(
                pico.Polygon([[(3, 5), (3, -7), (2, 6)]]),
                properties={"color": "blue"}
            ),
        ])

        expected = pico.FeatureCollection([
            pico.Feature(
                pico.Point((1, 2)),
                properties={"color": "red"}
            ),
            pico.Feature(
                pico.Point((-3, -5)),
                properties={"color": "blue"}
            ),
            pico.Feature(
                pico.Polygon([[(3, 5), (3, -7), (2, 6)]]),
                properties={"color": "blue"}
            ),
        ])

        new = feats.after(
                lambda f: pico.Feature(pico.Point((-f.geometry.coordinates[0],
                                                   -f.geometry.coordinates[1])),
                                       f.properties),
                cond=lambda g: type(g).__name__ == "Feature" and \
                               type(g.geometry).__name__ == "Point" and \
                               g.properties.get("color") == "blue"
                )

        self.assertEqual(new, expected)

class ValidatorTests(unittest.TestCase):

    def test_coordinate_nesting(self):
        ring = [(1, 2), (3, 4), (0, 0), (1, 2)]
        for geometry_type, coordinates in (("Point", 1), ("LineString", (1, 2)),
                                           ("Polygon", ring), ("MultiPolygon", [ring])):
            with self.subTest(geometry_type=geometry_type), self.assertRaises(TypeError):
                validators.validate_coordinates(geometry_type, coordinates)

    def test_feature_contains_geometry(self):
        f = pico.Feature(pico.Point((1, 2)), {})
        with self.assertRaises(TypeError):
            pico.Feature(f, {})

    def test_feature_collection_contains_features(self):
        with self.assertRaises(TypeError):
            pico.FeatureCollection([
                pico.Point((1, 2)),
                pico.Point((6, 5)),
            ], {})

if __name__ == "__main__":
    unittest.main()
