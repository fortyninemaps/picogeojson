import unittest
from picogeojson import (Point, LineString, Polygon,
                         MultiPoint, MultiLineString, MultiPolygon,
                         GeometryCollection, Feature, FeatureCollection,
                         DEFAULTCRS)
from picogeojson.geojson import GeoJSON

class GeoJSONTests(unittest.TestCase):

    def setUp(self):
        self.geometrycollection = \
                GeometryCollection(
                    [Point((1, 2)),
                     Polygon([[(10, 10), (10, 11), (9, 11), (9, 10), (10, 10)]]),
                     LineString([(1, 1), (2, 2), (3, 3)]),
                     GeometryCollection(
                         [Point((3, 4)),
                          MultiPolygon([[[(0, 0), (3, 0), (3, 3), (0, 3), (0, 0)],
                                         [(1, 1), (1, 2), (2, 2), (2, 1), (1, 1)]],
                                        [[(0, 0), (1, 0), (1, 1), (0, 1), (0, 0)]],
                                        [[(0, 0), (3, 0), (3, 3), (0, 3), (0, 0)],
                                         [(1, 1), (1, 2), (2, 2), (2, 1), (1, 1)]],
                                        [[(0, 0), (100, 0), (100, 100), (0, 100), (0, 0)],
                                         [(10, 10), (10, 20), (20, 20), (20, 10), (10, 10)],
                                         [(50, 50), (50, 55), (55, 60), (60, 50), (50, 50)]]]),
                          Point((5, 6)),
                          LineString([(1, 1), (2, 2), (3, 3)]),
                          Polygon([[(1, 1), (0, 2), (-1, 1), (1, 0), (1, 1)]])],
                         DEFAULTCRS),
                     MultiPoint([(7, 8), (9, 10)]),
                     LineString([(1, 1), (2, 2), (3, 3)]),
                     Point((11, 12)),
                     LineString([(1, 1), (2, 2), (3, 3)]),
                     MultiLineString([[(1, 1), (2, 2), (3, 3)],
                                                  [(4, 4), (5, 5), (6, 6)]]),
                     ],
                    DEFAULTCRS)

        self.featurecollection = FeatureCollection([
            Feature(Point((-1, -2)), {"style": "stout"}),

            Feature(MultiPolygon([[[(0, 0), (3, 0), (3, 3), (0, 3), (0, 0)],
                                   [(1, 1), (1, 2), (2, 2), (2, 1), (1, 1)]],
                                  [[(0, 0), (1, 0), (1, 1), (0, 1), (0, 0)]],
                                  [[(0, 0), (3, 0), (3, 3), (0, 3), (0, 0)],
                                   [(1, 1), (1, 2), (2, 2), (2, 1), (1, 1)]],
                                  [[(0, 0), (100, 0), (100, 100), (0, 100), (0, 0)],
                                   [(10, 10), (10, 20), (20, 20), (20, 10), (10, 10)],
                                   [(50, 50), (50, 55), (55, 60), (60, 50), (50, 50)]]]),
                    {"style": "stout"}),
            Feature(LineString([(-1, -2), (-3, -4), (-5, -3)]),
                    {"style": "lager"}),
            Feature(Polygon([[(-1, -2), (-3, -4), (-5, -3), (-1, -2)]]),
                    {"style": "saison"}),
            Feature(MultiPoint([(-1, -2), (-3, -4), (-5, -3)]),
                    {"style": "kolsch"}),
            Feature(MultiLineString([[(0, 0), (1, 1), (2, 3)],
                                     [(5, 6), (1, 3), (4, 7)]]),
                    {"style": "pilsner"}),
        ], DEFAULTCRS)

    def test_get_points(self):
        result = GeoJSON(self.geometrycollection)
        count = 0
        for pt in result.points:
            self.assertTrue(isinstance(pt, Point))
            count += 1
        self.assertEqual(count, 4)

    def test_extract_geometries_from_features(self):
        point = Point((1, 2))
        feature = Feature(point, None)
        self.assertEqual(list(GeoJSON(feature).extract(Point)), [point])

        nested_point = Point((3, 4))
        line = LineString([(5, 6), (7, 8)])
        nested = Feature(GeometryCollection([line, GeometryCollection([nested_point])]), {})
        collection = GeoJSON(FeatureCollection([feature, Feature(None, None), nested]))
        self.assertCountEqual(collection.extract(Point), [point, nested_point])
        self.assertCountEqual(collection.points, [point, nested_point])
        self.assertEqual(list(collection.linestrings), [line])

    def test_extract_uses_nearest_enclosing_crs(self):
        projected = {"type": "name", "properties": {"name": "EPSG:3857"}}
        line = LineString([(-100, 10), (100, 20)])
        tagged = Point((1, 2), crs=DEFAULTCRS)
        geometry = GeometryCollection([line, tagged], crs=projected)
        feature = Feature(geometry, {"name": "example"}, id=1)
        collection = GeoJSON(FeatureCollection([feature], crs=DEFAULTCRS))

        for extracted in (next(collection.extract(LineString)), next(collection.linestrings)):
            self.assertEqual(extracted.crs, projected)
            self.assertEqual(extracted.coordinates, line.coordinates)
            self.assertIsNot(extracted, line)
        self.assertIs(next(collection.points), tagged)
        self.assertIsNone(line.crs)

        (extracted_feature,) = collection.extract_features(properties={"name": "example"})
        self.assertEqual(extracted_feature.crs, DEFAULTCRS)
        self.assertEqual(extracted_feature.id, feature.id)
        self.assertIs(extracted_feature.geometry, geometry)
        self.assertIsNot(extracted_feature, feature)
        self.assertIsNone(feature.crs)

    def test_get_linestrings(self):
        result = GeoJSON(self.geometrycollection)
        count = 0
        for ls in result.linestrings:
            self.assertTrue(isinstance(ls, LineString))
            count += 1
        self.assertEqual(count, 4)

    def test_get_polygons(self):
        result = GeoJSON(self.geometrycollection)
        count = 0
        for pg in result.polygons:
            self.assertTrue(isinstance(pg, Polygon))
            count += 1
        self.assertEqual(count, 2)

    def test_get_multipoints(self):
        result = GeoJSON(self.geometrycollection)
        count = 0
        for mpt in result.multipoints:
            self.assertTrue(isinstance(mpt, MultiPoint))
            count += 1
        self.assertEqual(count, 1)

    def test_get_multilinestrings(self):
        result = GeoJSON(self.geometrycollection)
        count = 0
        for mls in result.multilinestrings:
            self.assertTrue(isinstance(mls, MultiLineString))
            count += 1
        self.assertEqual(count, 1)

    def test_get_multipolygons(self):
        result = GeoJSON(self.geometrycollection)
        count = 0
        for mpg in result.multipolygons:
            self.assertTrue(isinstance(mpg, MultiPolygon))
            count += 1
        self.assertEqual(count, 1)

    def test_get_point_features(self):
        result = GeoJSON(self.featurecollection)
        count = 0
        for f in result.extract_features(Point):
            self.assertTrue(isinstance(f, Feature))
            self.assertTrue(isinstance(f.geometry, Point))
            count += 1
        self.assertEqual(count, 1)

    def test_get_linestring_features(self):
        result = GeoJSON(self.featurecollection)
        count = 0
        for f in result.extract_features(LineString):
            self.assertTrue(isinstance(f, Feature))
            self.assertTrue(isinstance(f.geometry, LineString))
            count += 1
        self.assertEqual(count, 1)

    def test_get_polygon_features(self):
        result = GeoJSON(self.featurecollection)
        count = 0
        for f in result.extract_features(Polygon):
            self.assertTrue(isinstance(f, Feature))
            self.assertTrue(isinstance(f.geometry, Polygon))
            count += 1
        self.assertEqual(count, 1)

    def test_get_multipoint_features(self):
        result = GeoJSON(self.featurecollection)
        count = 0
        for f in result.extract_features(MultiPoint):
            self.assertTrue(isinstance(f, Feature))
            self.assertTrue(isinstance(f.geometry, MultiPoint))
            count += 1
        self.assertEqual(count, 1)

    def test_get_multilinestring_features(self):
        result = GeoJSON(self.featurecollection)
        count = 0
        for f in result.extract_features(MultiLineString):
            self.assertTrue(isinstance(f, Feature))
            self.assertTrue(isinstance(f.geometry, MultiLineString))
            count += 1
        self.assertEqual(count, 1)

    def test_get_multipolygon_features(self):
        result = GeoJSON(self.featurecollection)
        count = 0
        for f in result.extract_features(MultiPolygon):
            self.assertTrue(isinstance(f, Feature))
            self.assertTrue(isinstance(f.geometry, MultiPolygon))
            count += 1
        self.assertEqual(count, 1)

    def test_features_argument_error(self):
        result = GeoJSON(self.featurecollection)
        with self.assertRaises(TypeError):
            [a for a in result.extract_features({"style": "stout"})]

    def test_get_by_attributes(self):
        result = GeoJSON(self.featurecollection)
        count = 0
        for f in result.extract_features(properties={"style": "stout"}):
            count += 1
        self.assertEqual(count, 2)
        for f in result.extract_features(properties={"style": "kolsch"}):
            self.assertTrue(isinstance(f.geometry, MultiPoint))

    def test_property_filters_handle_null_properties(self):
        park = Feature(Point((1, 2)), {"kind": "park"})
        missing = Feature(Point((2, 3)), None)
        null_kind = Feature(Point((3, 4)), {"kind": None})
        result = GeoJSON(FeatureCollection([park, missing, null_kind]))

        self.assertEqual(list(result.extract_features(properties={"kind": "park"})), [park])
        self.assertEqual(list(result.extract_features(properties={"kind": None})), [null_kind])
        self.assertCountEqual(result.extract_features(properties={}), [park, missing, null_kind])

        updated = result.map_features(lambda feature: feature.map_properties(lambda _: {"edited": True}),
                                      properties={"kind": "park"})
        self.assertEqual(updated.raw.features, [Feature(park.geometry, {"edited": True}), missing, null_kind])

    def test_map_geometries(self):
        m = GeoJSON(
                GeometryCollection([
                    Point((1, 2)),
                    LineString([(5, 7), (2, 4), (5, 9)]),
                    MultiPoint([(0, 3), (12, 5), (6, 2), (8, 9)]),
                ])
        )

        expected_original = GeometryCollection([
                    Point((1, 2)),
                    LineString([(5, 7), (2, 4), (5, 9)]),
                    MultiPoint([(0, 3), (12, 5), (6, 2), (8, 9)]),
                ])

        expected_new = GeometryCollection([
                    Point((-1, -2)),
                    LineString([(5, 7), (2, 4), (5, 9)]),
                    MultiPoint([(0, 3), (12, 5), (6, 2), (8, 9)]),
                ])

        m2 = m.map(lambda pt: Point((-pt.coordinates[0], -pt.coordinates[1])),
                   Point)

        self.assertEqual(m.raw, expected_original)
        self.assertEqual(m2.raw, expected_new)

    def test_map_geometries_to_feature_fails(self):
        m = GeoJSON(
                GeometryCollection([
                    Point((1, 2)),
                    LineString([(5, 7), (2, 4), (5, 9)]),
                    MultiPoint([(0, 3), (12, 5), (6, 2), (8, 9)]),
                ])
        )

        with self.assertRaises(TypeError):
            m2 = m.map(lambda pt: Feature(
                                    Point((-pt.coordinates[0], -pt.coordinates[1])),
                                    {}
                       ), Point)

    def test_map_features(self):
        m = GeoJSON(
                FeatureCollection([
                    Feature(Point((1, 0)), {"color": "red"}),
                    Feature(Point((3, 2)), {"color": "blue"}),
                ])
        )

        expected = FeatureCollection([
                    Feature(Point((-1, 0)), {"color": "red"}),
                    Feature(Point((-3, 2)), {"color": "blue"}),
                ])

        new = m.map_features(
                lambda f: Feature(Point((-f.geometry.coordinates[0],
                                         f.geometry.coordinates[1])),
                                 f.properties)
        )
        self.assertEqual(new.raw, expected)

    def test_map_features_by_properties(self):
        m = GeoJSON(
                FeatureCollection([
                    Feature(Point((1, 0)), {"color": "red"}),
                    Feature(Point((3, 2)), {"color": "blue"}),
                ])
        )

        expected = FeatureCollection([
                    Feature(Point((1, 0)), {"color": "red"}),
                    Feature(Point((-3, 2)), {"color": "blue"}),
                ])

        new = m.map_features(
                lambda f: Feature(Point((-f.geometry.coordinates[0],
                                         f.geometry.coordinates[1])),
                                  f.properties),
                properties={"color": "blue"}
        )
        self.assertEqual(new.raw, expected)

    def test_map_features_by_geometry_type_and_properties(self):
        park = Feature(Point((1, 2)), {"kind": "park"})
        school = Feature(Point((3, 4)), {"kind": "school"})
        path = Feature(LineString([(5, 6), (7, 8)]), {"kind": "park"})
        unlocated = Feature(None, {"kind": "park"})
        result = GeoJSON(FeatureCollection([park, school, path, unlocated]))

        def edit(feature):
            return feature.map_properties(lambda _: {"edited": True})

        self.assertEqual(result.map_features(edit, geometry_type=Point).raw.features,
                         [edit(park), edit(school), path, unlocated])
        updated = result.map_features(edit, geometry_type=Point, properties={"kind": "park"})
        self.assertEqual(updated.raw.features, [edit(park), school, path, unlocated])
        self.assertEqual(list(result.extract_features(Point, {"kind": "park"})), [park])


if __name__ == "__main__":
    unittest.main()
