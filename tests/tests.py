import json
import io
import math
import os
import pathlib
import unittest
from decimal import Decimal, localcontext
from fractions import Fraction
from tempfile import TemporaryDirectory

import picogeojson as pico
from picogeojson import Serializer, Deserializer, DEFAULTCRS
from picogeojson.transformations import merge, burst
import picogeojson.bbox as bbox
from picogeojson.serializer import fixed_precision
from picogeojson.geojson import GeoJSON
from picogeojson.longitude import LongitudeFrame

from type_tests import (AfterTests, ClosedRingTests, FuncTests, GeometryCompatibilityTests,
                        InvalidCoordTests, ValidatorTests)
from geojson_tests import GeoJSONTests
from clipping_height_tests import ClippingHeightTests, SeamEventPlacementTests
from polar_regression_tests import PolarRegressionTests
from orientation_tests import DecimalHalfTurnTests, NearlyCollinearRingTests, SeamRoundingTests

TESTDATA = "tests/"

class DeserializerTests(unittest.TestCase):

    def setUp(self):
        self.deserializer = Deserializer()
        return

    def test_shorthand(self):
        res = pico.fromfile(os.path.join(TESTDATA, 'point.json'))
        self.assertEqual(res.raw.coordinates, [100.0, 0.0])
        return

    def test_foreign_members_are_ignored_but_feature_properties_survive(self):
        point = {"type": "Point", "coordinates": [1, 2]}
        feature = {"type": "Feature", "geometry": point, "properties": {"title": "Example"}}
        source = {**feature, "title": "Foreign", "geometry": {**point, "title": "Foreign"}}
        for parsed in (pico.fromdict(source), pico.fromstring(json.dumps(source))):
            self.assertEqual(pico.todict(parsed.raw, write_bbox=False), feature)
            self.assertEqual(json.loads(pico.tostring(parsed.raw.geometry, write_bbox=False)), point)

    def test_fromdict(self):
        d = {
                "type": "Feature",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[(0, 0), (1, 0), (1, 1), (0, 1), (0, 0)]]
                },
                "properties": {
                    "cover": "water",
                    "color": "blue"
                }
        }
        geom = pico.fromdict(d)
        self.assertEqual(d["geometry"]["coordinates"], geom.raw.geometry.coordinates)
        self.assertEqual(d["properties"], geom.raw.properties)
        return

    def test_fromdict_closes_open_polygon_rings_without_mutating_input(self):
        open_ring = [(0, 0), (1, 0), (1, 1)]
        closed_ring = [*open_ring, open_ring[0]]
        for ring_type in (list, tuple):
            for geometry_type in ("Polygon", "MultiPolygon"):
                with self.subTest(ring_type=ring_type, geometry_type=geometry_type):
                    ring = ring_type(open_ring)
                    coordinates = [ring] if geometry_type == "Polygon" else [[ring]]
                    source = {"type": geometry_type, "coordinates": coordinates}

                    result = pico.fromdict(source).raw

                    self.assertEqual(ring, ring_type(open_ring))
                    expected = [closed_ring] if geometry_type == "Polygon" else [[closed_ring]]
                    self.assertEqual(result.coordinates, expected)

    def test_shorthand_result(self):
        res = pico.fromfile(os.path.join(TESTDATA, 'point.json'))
        self.assertEqual(type(res), GeoJSON)
        for pt in res.points:
            self.assertEqual(pt.coordinates, [100.0, 0.0])
        return

    def test_shorthand_string(self):
        with open(os.path.join(TESTDATA, 'point.json'), 'r') as f:
            string = f.read()
        res = pico.fromstring(string)
        self.assertEqual(res.raw.coordinates, [100.0, 0.0])
        return

    def test_shorthand_string_result(self):
        with open(os.path.join(TESTDATA, 'point.json'), 'r') as f:
            string = f.read()
        res = pico.fromstring(string)
        self.assertEqual(type(res), GeoJSON)
        for pt in res.points:
            self.assertEqual(pt.coordinates, [100.0, 0.0])
        return

    def test_point_read(self):
        res = self.deserializer.fromfile(os.path.join(TESTDATA, 'point.json'))
        self.assertEqual(res.raw.coordinates, [100.0, 0.0])

        # check __call__ version
        res = self.deserializer(os.path.join(TESTDATA, 'point.json'))
        self.assertEqual(res.raw.coordinates, [100.0, 0.0])
        return

    def test_point_read_fileobject(self):
        with open(os.path.join(TESTDATA, 'point.json'), 'r') as f:
            res = self.deserializer.fromfile(f)
        self.assertEqual(res.raw.coordinates, [100.0, 0.0])

        # check __call__ version
        with open(os.path.join(TESTDATA, 'point.json'), 'r') as f:
            res = self.deserializer(f)
        self.assertEqual(res.raw.coordinates, [100.0, 0.0])
        return

    def test_linestring_read(self):
        res = self.deserializer.fromfile(os.path.join(TESTDATA, 'linestring.json'))
        self.assertEqual(res.raw.coordinates, [[100.0, 0.0], [101.0, 1.0]])
        return

    def test_polygon_read(self):
        res = self.deserializer.fromfile(os.path.join(TESTDATA, 'polygon.json'))
        self.assertEqual(res.raw.coordinates,
            [[[100.0, 0.0], [101.0, 0.0], [101.0, 1.0], [100.0, 1.0], [100.0, 0.0]]])
        return

    def test_polygon_read_pathlib(self):
        res = self.deserializer.fromfile(pathlib.Path(TESTDATA) / 'polygon.json')
        self.assertEqual(res.raw.coordinates,
            [[[100.0, 0.0], [101.0, 0.0], [101.0, 1.0], [100.0, 1.0], [100.0, 0.0]]])
        return

    def test_multipoint_read(self):
        res = self.deserializer.fromfile(os.path.join(TESTDATA, 'multipoint.json'))
        self.assertEqual(res.raw.coordinates, [[100.0, 0.0], [101.0, 1.0]])
        return

    def test_multilinestring_read(self):
        res = self.deserializer.fromfile(os.path.join(TESTDATA, 'multilinestring.json'))
        self.assertEqual(res.raw.coordinates, [[[100.0, 0.0], [101.0, 1.0]],
                                           [[102.0, 2.0], [103.0, 3.0]]])
        return

    def test_multipolygon_read(self):
        res = self.deserializer.fromfile(os.path.join(TESTDATA, 'multipolygon.json'))
        self.assertEqual(res.raw.coordinates,
            [[[[102.0, 2.0], [103.0, 2.0], [103.0, 3.0], [102.0, 3.0], [102.0, 2.0]]],
             [[[100.0, 0.0], [101.0, 0.0], [101.0, 1.0], [100.0, 1.0], [100.0, 0.0]],
              [[100.2, 0.2], [100.2, 0.8], [100.8, 0.8], [100.8, 0.2], [100.2, 0.2]]]])
        return

    def test_geometrycollection_read(self):
        res = self.deserializer.fromfile(os.path.join(TESTDATA, 'geometrycollection.json'))
        self.assertEqual(len(res.raw.geometries), 2)
        self.assertTrue(isinstance(res.raw.geometries[0], pico.Point))
        self.assertTrue(isinstance(res.raw.geometries[1], pico.LineString))
        return

    def test_feature_read(self):
        fc = self.deserializer.fromfile(os.path.join(TESTDATA, 'feature.json')).raw
        self.assertEqual(fc.id, 0)
        self.assertEqual(fc.geometry.coordinates,
            [[[100.0, 0.0], [101.0, 0.0], [101.0, 1.0], [100.0, 1.0], [100.0, 0.0]]])
        self.assertEqual(type(fc.geometry).__name__, "Polygon")
        self.assertEqual(fc.properties["name"], "Strathcona")

    def test_invalid_polygon_coordinates_raise_validation_error(self):
        for geometry_type, coordinates in (("Polygon", [[]]), ("MultiPolygon", [[[]]])):
            with self.subTest(geometry_type=geometry_type):
                with self.assertRaisesRegex(ValueError, "Linear ring must contain"):
                    pico.fromstring(json.dumps({"type": geometry_type, "coordinates": coordinates}))

    def test_featurecollection_read(self):
        fc = self.deserializer.fromfile(os.path.join(TESTDATA, 'featurecollection.json')).raw
        self.assertTrue(isinstance(fc.features[0].geometry, pico.Point))
        self.assertEqual(fc.features[0].geometry.coordinates, [102.0, 0.5])
        self.assertEqual(fc.features[0].properties, {"prop0": "value0"})

        self.assertTrue(isinstance(fc.features[1].geometry, pico.LineString))
        self.assertEqual(fc.features[1].geometry.coordinates,
                        [[102.0, 0.0], [103.0, 1.0], [104.0, 0.0], [105.0, 1.0]])
        self.assertEqual(fc.features[1].properties,
                        {"prop0": "value0", "prop1": 0.0})

        self.assertTrue(isinstance(fc.features[2].geometry, pico.Polygon))
        self.assertEqual(fc.features[2].geometry.coordinates,
                        [[[100.0, 0.0], [101.0, 0.0], [101.0, 1.0],
                          [100.0, 1.0], [100.0, 0.0]]])
        self.assertEqual(fc.features[2].properties,
                        {"prop0": "value0", "prop1": {"this": "that"}})
        return

    def test_parse_inherits_crs_before_using_default(self):
        projected = {"type": "name", "properties": {"name": "EPSG:3857"}}
        line = {"type": "LineString", "coordinates": [[-100, 10], [100, 20]]}
        feature = {
            "type": "Feature", "properties": {},
            "geometry": {"type": "GeometryCollection", "geometries": [line, {**line, "crs": DEFAULTCRS}]},
        }
        data = {"type": "FeatureCollection", "features": [feature]}
        for result in (pico.fromdict({**data, "crs": projected}),
                       pico.fromstring(json.dumps(data), defaultcrs=projected)):
            parsed = result.raw.features[0]
            self.assertEqual(parsed.crs, projected)
            self.assertEqual(parsed.geometry.crs, projected)
            inherited, explicit = parsed.geometry.geometries
            self.assertEqual(inherited.crs, projected)
            self.assertEqual(explicit.crs, DEFAULTCRS)
            with self.assertRaisesRegex(ValueError, "antimeridian cutting requires CRS84"):
                pico.todict(inherited, antimeridian_cutting=True)
            self.assertEqual(pico.todict(inherited)["type"], "LineString")
            self.assertEqual(pico.todict(explicit)["type"], "MultiLineString")

class SerializerTests(unittest.TestCase):

    def setUp(self):
        self.serializer = Serializer(write_crs=True)
        return

    def test_shorthand(self):
        pt = pico.Point((44.0, 17.0), DEFAULTCRS)
        d = json.loads(pico.tostring(pt))
        self.assertEqual(tuple(pt.coordinates), tuple(d["coordinates"]))
        self.assertTrue("crs" not in d)

        d = json.loads(pico.tostring(pt, write_crs=True))
        self.assertEqual(pt.crs, d["crs"])

    def test_shorthand_file(self):
        pt = pico.Point((44.0, 17.0), DEFAULTCRS)
        f = io.StringIO()
        pico.tofile(pt, f)
        f.seek(0)
        pt2 = pico.fromfile(f).raw
        f.close()
        self.assertEqual(tuple(pt.coordinates), tuple(pt2.coordinates))
        self.assertEqual(pt.crs, pt2.crs)

    def test_unicode_feature_round_trips_as_text_and_utf8(self):
        feature = pico.Feature(None, {"name": "Québec"}, crs=DEFAULTCRS)
        text = pico.tostring(feature)
        self.assertIsInstance(text, str)
        self.assertEqual(pico.fromstring(text).raw, feature)
        self.assertEqual(pico.fromstring(text.encode("utf-8")).raw, feature)
        self.assertEqual(pico.fromfile(io.BytesIO(text.encode("utf-8"))).raw, feature)

        with TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "feature.json"
            pico.tofile(feature, path)
            self.assertEqual(path.read_bytes(), text.encode("utf-8"))
            self.assertEqual(pico.fromfile(path).raw, feature)

    def test_serialize_decimal_coordinates(self):
        point = pico.Point((Decimal("1.25"), Decimal("2.5")))
        self.assertEqual(json.loads(pico.tostring(point))["coordinates"], [1.25, 2.5])

    def test_tofile_preserves_existing_file_on_serialisation_error(self):
        feature = pico.Feature(pico.Point((1, 2)), {"value": object()})
        original = b'{"type":"Point","coordinates":[3,4]}'
        with TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "point.json"
            for destination in (path, str(path)):
                with self.subTest(destination=destination):
                    path.write_bytes(original)
                    with self.assertRaises(TypeError):
                        pico.tofile(feature, destination)
                    self.assertEqual(path.read_bytes(), original)

    def test_todict(self):
        geom = pico.Feature(pico.Polygon([[(0, 0), (1, 0), (1, 1), (0, 1), (0, 0)]]),
                            {"cover": "water", "color": "blue"})

        d = pico.todict(geom)
        self.assertEqual(d["geometry"]["coordinates"], geom.geometry.coordinates)
        self.assertEqual(d["properties"], geom.properties)
        return

    def test_todict_preserves_independent_multipolygon_ring_lists(self):
        ring = [(0, 0), (1, 0), (1, 1), (0, 0)]
        geom = pico.MultiPolygon([[ring]])
        coordinates = pico.todict(geom)["coordinates"]
        self.assertEqual(coordinates, [[ring]])

        polygon = coordinates.pop()
        polygon.pop().pop()
        self.assertEqual(geom.coordinates, [[ring]])

    def test_serialize_rejects_mutated_coordinates(self):
        line = pico.LineString([(1, 2), (3, 4)])
        feature = pico.Feature(line, {})
        line.coordinates[1] = (3, float("nan"))
        for serialise in (pico.todict, pico.tostring):
            with self.subTest(serialise=serialise):
                with self.assertRaisesRegex(ValueError, "coordinate ordinates must be finite"):
                    serialise(feature, write_bbox=False, antimeridian_cutting=False)

        line.coordinates.pop()
        with self.assertRaisesRegex(ValueError, "LineString must contain at least 2 positions"):
            pico.tostring(feature)

    def test_serialize_rejects_non_finite_generated_coordinates(self):
        line = pico.LineString([(170, 0, 1e308), (-175, 30, 1e308)])
        with self.assertRaisesRegex(ValueError, "coordinate ordinates must be finite"):
            pico.todict(line, write_bbox=False)

    def test_serialize_point(self):
        pt = pico.Point((44.0, 17.0), DEFAULTCRS)
        s = self.serializer(pt)
        d = json.loads(s)
        self.assertEqual(tuple(pt.coordinates), tuple(d["coordinates"]))
        return

    def test_serialize_linestring(self):
        linestring = pico.LineString([[44.0, 17.0], [43.0, 17.5], [-2.1, 4.0]],
                                     DEFAULTCRS)
        s = self.serializer(linestring)
        d = json.loads(s)
        self.assertEqual(list(linestring.coordinates), list(d["coordinates"]))
        return

    def test_serialize_polygon(self):
        polygon = pico.Polygon([[[44.0, 17.0], [43.0, 17.5], [-2.1, 4.0], [44.0, 17.0]],
                                [[1.0, 1.0], [0.8, -0.7], [0.5, -0.5], [1.0, 1.0]]],
                               DEFAULTCRS)
        s = self.serializer(polygon)
        d = json.loads(s)

        self.assertEqual(list(polygon.coordinates), list(d["coordinates"]))
        return

    def test_serialize_polygon_antimeridian(self):
        polygon = pico.Polygon([[(172, -20), (-179, -20), (-177, -25),
                                 (172, -25), (172, -20)]])
        s = self.serializer(polygon)
        d = json.loads(s)
        self.assertEqual(d["type"], "MultiPolygon")
        return

    def test_antimeridian_cutting_requires_crs84(self):
        path = [(-100, 10), (100, 20)]
        ring = [(-100, 10), (100, 10), (100, 20), (-100, 20), (-100, 10)]
        for crs in (
            {"type": "name", "properties": {"name": "EPSG:3857"}},
            {"type": "name", "properties": {"name": "EPSG:4326"}},
            {},
        ):
            for geom in (pico.Point((0, 0), crs), pico.LineString([(0, 0), (1, 1)], crs),
                         pico.LineString(path, crs), pico.MultiLineString([path], crs),
                         pico.Polygon([ring], crs), pico.MultiPolygon([[ring]], crs)):
                with self.subTest(crs=crs, geometry=type(geom).__name__):
                    with self.assertRaisesRegex(ValueError, "antimeridian cutting requires CRS84"):
                        pico.antimeridian.antimeridian_cut(geom)
                    with self.assertRaisesRegex(ValueError, "antimeridian cutting requires CRS84"):
                        pico.todict(geom, antimeridian_cutting=True)
                    result = pico.todict(geom, antimeridian_cutting=False)
                    self.assertEqual(result["type"], type(geom).__name__)
                    self.assertEqual(result["coordinates"], geom.coordinates)
                    self.assertEqual(pico.todict(geom), result)

    def test_antimeridian_cutting_accepts_crs84(self):
        names = ("urn:ogc:def:crs:OGC::CRS84", "OGC:CRS84", "https://www.opengis.net/def/crs/OGC/0/CRS84")
        named_crs = [{"type": "name", "properties": {"name": name}} for name in names]
        for crs in (None, DEFAULTCRS, *named_crs):
            with self.subTest(crs=crs):
                line = pico.LineString([(-100, 10), (100, 20)], crs)
                self.assertIsInstance(pico.antimeridian.antimeridian_cut(line), pico.MultiLineString)
                self.assertEqual(pico.todict(line, antimeridian_cutting=None)["type"], "MultiLineString")
                self.assertEqual(pico.todict(line, antimeridian_cutting=True)["type"], "MultiLineString")
                self.assertEqual(pico.todict(line, antimeridian_cutting=False)["type"], "LineString")

    def test_automatic_cutting_is_default_across_writers(self):
        projected = {"type": "name", "properties": {"name": "EPSG:3857"}}
        line = pico.LineString([(-100, 10), (100, 20)], crs=projected)
        expected = pico.tostring(line, antimeridian_cutting=False)
        self.assertEqual(Serializer()(line), expected)
        self.assertEqual(pico.tostring(line), expected)
        destination = io.StringIO()
        pico.tofile(line, destination)
        self.assertEqual(destination.getvalue(), expected)

    def test_antimeridian_cutting_uses_enclosing_crs(self):
        projected = {"type": "name", "properties": {"name": "EPSG:3857"}}
        line = pico.LineString([(-100, 10), (100, 20)])
        tagged = pico.LineString(line.coordinates, crs=DEFAULTCRS)
        feature = pico.Feature(pico.GeometryCollection([line, tagged]), {}, id=1)
        collection = pico.FeatureCollection([feature, pico.Feature(line, {})], crs=projected)
        for write_crs in (False, True):
            with self.subTest(write_crs=write_crs):
                with self.assertRaisesRegex(ValueError, "antimeridian cutting requires CRS84.*EPSG:3857"):
                    pico.todict(collection, write_crs=write_crs, antimeridian_cutting=True)
                data = pico.todict(collection, write_crs=write_crs)
                nested, sibling = data["features"]
                inherited, explicit = nested["geometry"]["geometries"]
                self.assertEqual(inherited["type"], "LineString")
                self.assertEqual(inherited["coordinates"], line.coordinates)
                self.assertEqual(explicit["type"], "MultiLineString")
                self.assertEqual(sibling["geometry"]["type"], "LineString")

        with self.assertRaisesRegex(ValueError, "antimeridian cutting requires CRS84"):
            pico.antimeridian.antimeridian_cut(collection)
        self.assertIsNone(line.crs)

        tagged_feature = pico.Feature(line, {}, crs=projected)
        with self.assertRaisesRegex(ValueError, "antimeridian cutting requires CRS84"):
            pico.todict(tagged_feature, antimeridian_cutting=True)
        result = pico.todict(tagged_feature)
        self.assertEqual(result["geometry"]["type"], "LineString")
        self.assertEqual(result["bbox"], [-100, 10, 100, 20])

        explicit_crs = pico.Feature(pico.GeometryCollection([tagged]), {}, crs=projected)
        self.assertEqual(pico.todict(explicit_crs)["geometry"]["geometries"][0]["type"],
                         "MultiLineString")
        cut = pico.antimeridian.antimeridian_cut(explicit_crs)
        self.assertIsInstance(cut.geometry.geometries[0], pico.MultiLineString)

    def test_serialize_multipoint(self):
        multipoint = pico.MultiPoint([[44.0, 17.0], [43.0, 17.5], [-2.1, 4.0]],
                                     DEFAULTCRS)
        s = self.serializer(multipoint)
        d = json.loads(s)
        self.assertEqual(list(multipoint.coordinates), list(d["coordinates"]))
        return

    def test_serialize_multilinestring(self):
        multilinestring = pico.MultiLineString(
                            [[[44.0, 17.0], [43.0, 17.5], [-2.1, 4.0]],
                             [[49.0, -3.0], [48.0, -2.5], [2.9, -16.0]]],
                            DEFAULTCRS)
        s = self.serializer(multilinestring)
        d = json.loads(s)
        self.assertEqual(list(multilinestring.coordinates), list(d["coordinates"]))
        return

    def test_serialize_multipolygon(self):
        multipolygon = pico.MultiPolygon(
                            [[[[44.0, 17.0], [43.0, 17.5], [-2.1, 4.0], [44.0, 17.0]],
                              [[1.0, 1.0], [0.8, -0.7], [0.5, -0.5], [1.0, 1.0]]],
                             [[[49.0, -3.0], [48.0, -2.5], [2.9, -16.0], [49.0, -3.0]]]],
                            DEFAULTCRS)
        s = self.serializer(multipolygon)
        d = json.loads(s)
        self.assertEqual(list(multipolygon.coordinates), list(d["coordinates"]))
        return

    def test_serialize_geometrycollection(self):
        collection = pico.GeometryCollection(
                            [pico.Point((3, 4), None),
                             pico.Point((5, 6), None),
                             pico.LineString([(1, 2), (3, 4), (3, 2)], None)],
                            DEFAULTCRS)
        s = self.serializer(collection)
        d = json.loads(s)
        self.assertEqual(len(d.get("geometries", [])), 3)
        self.assertEqual(d.get("crs", ""), DEFAULTCRS)
        return

    def test_serialize_geometrycollection_empty(self):
        collection = pico.GeometryCollection([], DEFAULTCRS)
        s = self.serializer(collection)
        d = json.loads(s)
        self.assertEqual(len(d.get("geometries", [0])), 0)
        self.assertEqual(d.get("crs", ""), DEFAULTCRS)
        return

    def test_top_bbox_only_geometry_collection(self):
        collection = pico.GeometryCollection(
                            [pico.Point((3, 4), None),
                             pico.Polygon([[(5, 6), (7, 8), (9, 10), (5, 6)]], None),
                             pico.LineString([(1, 2), (3, 4), (3, 2)], None)],
                            DEFAULTCRS)
        s = self.serializer(collection)
        d = json.loads(s)
        self.assertFalse(d["geometries"][1].get("bbox", False))
        self.assertFalse(d["geometries"][2].get("bbox", False))
        self.assertTrue(d.get("bbox", False) is not False)

    def test_top_bbox_only_feature_collection(self):
        collection = pico.FeatureCollection(
                [pico.Feature(pico.Point((7,3), None), {"type": "city"}, None, None),
                 pico.Feature(pico.LineString([(1,2), (1,3), (2, 2)], None),
                             {"type": "river"}, None, None),
                 pico.Feature(pico.Polygon([[(1,2), (1,3), (2, 2), (1, 2)]], None),
                             {"type": "boundary"}, None, None)],
                DEFAULTCRS)
        s = self.serializer(collection)
        d = json.loads(s)
        self.assertFalse(d["features"][1]["geometry"].get("bbox", False))
        self.assertFalse(d["features"][2]["geometry"].get("bbox", False))
        self.assertTrue(d.get("bbox", False) is not False)

    def test_serialize_feature(self):
        feature = pico.Feature(pico.Point((1,2), None), {"type": "city"}, 1, DEFAULTCRS)
        s = self.serializer(feature)
        d = json.loads(s)
        self.assertEqual(d.get("geometry", {}).get("type", ""), "Point")
        self.assertEqual(d.get("id", 0), 1)
        self.assertEqual(d.get("properties", {}).get("type", ""), "city")
        return

    def test_feature_with_null_members_round_trips(self):
        data = {"type": "Feature", "geometry": None, "properties": None, "id": "unlocated"}
        feature = pico.fromstring(json.dumps(data)).raw
        self.assertIsInstance(feature, pico.Feature)
        self.assertIsNone(feature.geometry)
        self.assertIsNone(feature.properties)
        self.assertIsNone(bbox.feature_bbox(feature))
        self.assertEqual(json.loads(pico.tostring(feature)), data)

    def test_feature_collection_bbox_uses_only_located_features(self):
        unlocated = {"type": "Feature", "geometry": None, "properties": {}}
        located = {"type": "Feature", "geometry": {"type": "Point", "coordinates": [3, 7]},
                   "properties": None}
        for features, expected_bbox in (([unlocated], None), ([unlocated, located], [3, 7, 3, 7])):
            with self.subTest(features=features):
                result = pico.fromdict({"type": "FeatureCollection", "features": features})
                collection = result.raw
                self.assertCountEqual(result.extract_features(), collection.features)
                self.assertEqual(list(result.extract_features(pico.Point)), list(collection.features[1:]))
                self.assertEqual(bbox.feature_collection_bbox(collection), expected_bbox)
                data = pico.todict(collection)
                self.assertEqual(data["features"], features)
                if expected_bbox is None:
                    self.assertNotIn("bbox", data)
                else:
                    self.assertEqual(data["bbox"], expected_bbox)

    def test_serialize_featurecollection(self):
        collection = pico.FeatureCollection(
                [pico.Feature(pico.Point((7,3), None), {"type": "city"}, None, None),
                 pico.Feature(pico.LineString([(1,2), (1,3), (2, 2)], None),
                             {"type": "river"}, None, None),
                 pico.Feature(pico.Polygon([[(1,2), (1,3), (2, 2), (2, 1), (1,2)]], None),
                             {"type": "boundary"}, None, None)],
                DEFAULTCRS)
        s = self.serializer(collection)
        d = json.loads(s)
        self.assertEqual(len(d.get("features", [])), 3)
        self.assertEqual(d.get("crs", ""), DEFAULTCRS)
        return

    def test_serialize_featurecollection_empty(self):
        collection = pico.FeatureCollection([], DEFAULTCRS)
        s = self.serializer(collection)
        d = json.loads(s)
        self.assertEqual(len(d.get("features", [0])), 0)
        self.assertEqual(d.get("crs", ""), DEFAULTCRS)
        return

    def test_dedup_crs_geometrycollection(self):
        crs = {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}}
        collection = pico.GeometryCollection(
                [pico.Point((1, 2), crs=crs)],
                crs=crs)
        s = self.serializer(collection)
        self.assertEqual(s.count('"crs"'), 1)

    def test_dedup_crs_feature(self):
        crs = {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}}
        feature = pico.Feature(pico.Point((1, 2), crs=crs),
                                      {"type": "tree"}, id=1, crs=crs)
        s = self.serializer(feature)
        self.assertEqual(s.count('"crs"'), 1)

    def test_dedup_crs_feature_collection(self):
        crs = {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}}
        coll = pico.FeatureCollection(
                    [pico.Feature(pico.Point((1, 2), crs=crs),
                                         {"type": "tree"}, id=1, crs=crs),
                     pico.Feature(pico.LineString([(1, 2), (2, 3)], crs=crs),
                                         {"type": "fence"}, id=2, crs=crs),
                     pico.Feature(pico.Point((5, 4), crs=crs),
                                         {"type": "pothole"}, id=3, crs=crs)],
                    crs=crs)
        s = self.serializer(coll)
        self.assertEqual(s.count('"crs"'), 1)

    def test_serialize_feature_preserves_child_crs(self):
        projected = {"type": "name", "properties": {"name": "EPSG:3857"}}
        path = [(-100, 10), (100, 20)]
        line = pico.LineString(path, crs=projected)
        for parent_crs in (None, DEFAULTCRS):
            with self.subTest(parent_crs=parent_crs):
                feature = pico.Feature(line, {}, crs=parent_crs)
                text = self.serializer(feature)
                written = json.loads(text)
                self.assertEqual(written["crs"], projected)
                self.assertNotIn("crs", written["geometry"])
                reread = pico.fromstring(text).raw
                self.assertEqual(reread.geometry.crs, projected)
                geometry = pico.todict(reread)["geometry"]
                self.assertEqual(geometry["type"], "LineString")
                self.assertEqual(geometry["coordinates"], [list(point) for point in path])
                self.assertNotIn("crs", geometry)

    def test_serialize_collection_keeps_crs_overrides_and_omits_duplicates(self):
        projected = {"type": "name", "properties": {"name": "EPSG:3857"}}
        inherited = pico.LineString([(-100, 10), (100, 20)])
        tagged = pico.LineString(inherited.coordinates, crs=DEFAULTCRS)
        nested = pico.GeometryCollection([inherited, tagged], crs=projected)
        outer = pico.GeometryCollection([nested], crs=projected)
        feature = pico.Feature(outer, {}, crs=projected)
        geographic = pico.Feature(pico.Point((1, 2)), {})
        collection = pico.FeatureCollection([feature, geographic], crs=DEFAULTCRS)

        for write_crs in (None, True):
            with self.subTest(write_crs=write_crs):
                data = pico.todict(collection, write_crs=write_crs)
                self.assertEqual(data.get("crs"), DEFAULTCRS if write_crs else None)
                member, geographic_data = data["features"]
                self.assertNotIn("crs", geographic_data)
                self.assertEqual(member["crs"], projected)
                self.assertNotIn("crs", member["geometry"])
                nested_data = member["geometry"]["geometries"][0]
                self.assertNotIn("crs", nested_data)
                inherited_data, tagged_data = nested_data["geometries"]
                self.assertNotIn("crs", inherited_data)
                self.assertEqual(inherited_data["type"], "LineString")
                self.assertEqual(tagged_data["crs"], DEFAULTCRS)
                self.assertEqual(tagged_data["type"], "MultiLineString")

                read = pico.fromdict(data).raw
                read_nested = read.features[0].geometry.geometries[0]
                self.assertEqual([line.crs for line in read_nested.geometries], [projected, DEFAULTCRS])

    def test_serialize_hoists_common_crs_through_nested_collections(self):
        projected = {"type": "name", "properties": {"name": "EPSG:3857"}}
        left = pico.Point((1, 2), crs=projected)
        right = pico.Point((3, 4), crs=projected)
        nested = pico.GeometryCollection([left, pico.GeometryCollection([right])])
        collection = pico.FeatureCollection([pico.Feature(nested, {}), pico.Feature(right, {})])

        for write_crs in (None, True):
            with self.subTest(write_crs=write_crs):
                text = pico.tostring(collection, write_crs=write_crs)
                self.assertEqual(text.count('"crs"'), 1)
                self.assertEqual(json.loads(text)["crs"], projected)
                read = pico.fromstring(text)
                self.assertEqual([point.crs for point in read.points], [projected] * 3)

        self.assertNotIn('"crs"', pico.tostring(collection, write_crs=False))
        self.assertIsNone(collection.crs)
        self.assertIsNone(nested.crs)

    def test_serialize_hoists_crs84_with_implicitly_geographic_members(self):
        collection = pico.GeometryCollection([
            pico.Point((1, 2)),
            pico.Point((3, 4), crs=DEFAULTCRS),
            pico.Point((5, 6), crs=DEFAULTCRS),
        ])
        explicit = pico.todict(collection, write_crs=True)
        self.assertEqual(explicit["crs"], DEFAULTCRS)
        self.assertTrue(all("crs" not in member for member in explicit["geometries"]))
        self.assertNotIn('"crs"', pico.tostring(collection))

    def test_serialize_default_mode_preserves_alternative_crs(self):
        alternative = {"type": "name", "properties": {"name": "EPSG:3857"}}
        unknown = {"type": "name", "properties": {"name": "example:custom"}}
        for crs, expected in ((None, None), (DEFAULTCRS, None),
                              (alternative, alternative), (unknown, unknown)):
            with self.subTest(crs=crs):
                point = pico.Point((1, 2), crs=crs)
                dictionary = pico.todict(point)
                self.assertEqual(dictionary.get("crs"), expected)
                self.assertEqual(json.loads(Serializer()(point)).get("crs"), expected)
                self.assertEqual(json.loads(pico.tostring(point)).get("crs"), expected)

                output = io.StringIO()
                pico.tofile(point, output)
                self.assertEqual(json.loads(output.getvalue()).get("crs"), expected)

    def test_serialize_precision_point(self):
        pt = pico.Point((44.1234567, 17.0987654))
        ser = Serializer(precision=3)
        s = ser(pt)
        d = json.loads(s)
        self.assertEqual((44.123, 17.099), tuple(d["coordinates"]))
        return

    def test_rounded_half_turn_keeps_its_side_of_the_globe(self):
        shell = [(-0.00999, 0), (179.98999, 0), (179.98999, 10), (-0.00999, 10)]
        wire = pico.tostring(pico.Polygon([shell]), precision=2, write_bbox=False)
        data = json.loads(wire)
        self.assertEqual(data["type"], "Polygon")
        ring, = data["coordinates"]
        self.assertIn([89.99, 0], ring)
        self.assertIn([89.99, 10], ring)
        self.assertEqual(pico.tostring(pico.fromstring(wire).raw, precision=2, write_bbox=False), wire)
        elevated = pico.Polygon([[(*xy, 1e20) for xy in shell]])
        wire = pico.tostring(elevated, precision=2)
        self.assertTrue(all(z == 1e20 for _, _, z in json.loads(wire)["coordinates"][0]))

        thin = [(-0.00999, 0), (179.98999, 0.01), (179.98999, 0.02), (-0.00999, 0.01)]
        with self.assertRaisesRegex(ValueError, "cannot be subdivided at the requested precision"):
            pico.tostring(pico.Polygon([thin]), precision=2)

    def test_decimal_half_turn_round_trip(self):
        west, east = Decimal("-0.01"), Decimal("179.99")
        for ring in ([(west, 0), (east, 0), (east, 10), (west, 10)],
                     [(west, 0), (east, 0), (-170, 5), (170, 20), (0, 20)]):
            wire = pico.tostring(pico.Polygon([ring]), write_bbox=False)
            self.assertEqual(pico.tostring(pico.fromstring(wire).raw, write_bbox=False), wire)

    def test_serialize_precision_bbox(self):
        ls = pico.LineString([(-1.1111111, 2.2222222), (3.3333333, -7.7777777)])
        ser = Serializer(precision=3, write_bbox=True)
        s = ser(ls)
        d = json.loads(s)
        self.assertEqual([-1.111, -7.778, 3.333, 2.222], d["bbox"])
        return

    def test_serialize_precision_drops_collapsed_polygon_fragment(self):
        shell = [(170, 0), (-179.99999, 0), (-179.99999, 1), (170, 1), (170, 0)]
        polygon = pico.Polygon([shell])
        self.assertEqual(len(pico.todict(polygon)["coordinates"]), 2)

        surviving_part = [[[170, 0], [180, 0], [180, 1], [170, 1], [170, 0]]]
        for geom, expected_type, expected_coordinates in (
            (polygon, "Polygon", surviving_part),
            (pico.MultiPolygon([[shell]]), "MultiPolygon", [surviving_part]),
        ):
            with self.subTest(expected_type=expected_type):
                self.assertEqual(pico.todict(geom, precision=3), {
                    "type": expected_type,
                    "coordinates": expected_coordinates,
                    "bbox": [170, 0, 180, 1],
                })

    def test_serialize_precision_drops_collinear_hole(self):
        shell = [(170, 0), (-170, 0), (-170, 3), (170, 3), (170, 0)]
        collinear = [(171.1, 0.2), (171.2, 0.3), (171.3, 0.4001), (171.1, 0.2)]
        small = [(172, 1), (172, 1.001), (172.001, 1), (172, 1)]
        polygon = pico.Polygon([shell, collinear, small])

        output = pico.todict(polygon, precision=3)
        self.assertEqual(output["type"], "MultiPolygon")
        east, west = output["coordinates"]
        self.assertEqual(len(east), 2)
        self.assertEqual(set(map(tuple, east[1])), set(small))
        self.assertEqual(len(west), 1)

    def test_serialize_precision_when_all_polygon_parts_collapse(self):
        shell = [(179.99999, 0), (-179.99999, 0), (-179.99999, 1),
                 (179.99999, 1), (179.99999, 0)]
        polygon = pico.Polygon([shell], crs=DEFAULTCRS)
        empty = {"type": "GeometryCollection", "geometries": []}
        self.assertEqual(pico.todict(polygon, precision=3, write_crs=True),
                         {**empty, "crs": DEFAULTCRS})

        feature = pico.Feature(polygon, {"name": "seam"}, id=1)
        serialised = pico.tostring(feature, precision=3)
        self.assertEqual(json.loads(serialised), {
            "type": "Feature", "geometry": empty, "properties": {"name": "seam"}, "id": 1,
        })
        self.assertEqual(pico.fromstring(serialised).raw.geometry.geometries, [])

    def test_serialize_precision_drops_collapsed_polygon_without_cutting(self):
        shell = [(0, 0), (0.0001, 0), (0.0001, 1), (0, 1), (0, 0)]
        self.assertEqual(
            pico.todict(pico.Polygon([shell]), precision=3, antimeridian_cutting=False),
            {"type": "GeometryCollection", "geometries": []},
        )


class SpiralStripTests(unittest.TestCase):
    def setUp(self):
        # Sample a three-turn spiral on a sphere of radius 6,371 km. At each
        # interior station, go 500 m either way along the perpendicular great
        # circle. Join the two shores at each pole to form the tips.
        half_width = 0.5 / 6371
        left, right = [(0, -90)], [(0, -90)]
        for lat in [-89.995, *range(-89, 90), 89.995]:
            phi = math.radians(lat)
            lon = 6 * (lat + 90)
            heading = math.atan2(6 * math.cos(phi), 1)
            for path, sign in ((left, -1), (right, 1)):
                bearing = heading + sign * math.pi / 2
                y = math.asin(math.sin(phi) * math.cos(half_width)
                              + math.cos(phi) * math.sin(half_width) * math.cos(bearing))
                dx = math.atan2(math.sin(bearing) * math.sin(half_width) * math.cos(phi),
                                math.cos(half_width) - math.sin(phi) * math.sin(y))
                path.append((lon + math.degrees(dx), math.degrees(y)))
        for path in (left, right):
            path.append((1080, 90))
        self.lifted = right + left[-2::-1]
        self.wrapped = [((lon + 180) % 360 - 180, lat) for lon, lat in self.lifted]

    def test_spiral_unwinds_on_return(self):
        steps = [(b[0] - a[0] + 180) % 360 - 180 for a, b in zip(self.wrapped, self.wrapped[1:])]
        tip = self.wrapped.index((0, 90))
        self.assertAlmostEqual(math.fsum(steps[:tip]), 1080)
        self.assertAlmostEqual(math.fsum(steps[tip:]), -1080)
        self.assertEqual(self.wrapped[0], self.wrapped[-1])

    def test_cut_three_turn_pole_to_pole_strip(self):
        source = pico.Polygon([self.wrapped])
        data = pico.todict(source)
        self.assertEqual(data["type"], "MultiPolygon")
        self.assertEqual(len(data["coordinates"]), 4)
        self.assertEqual(data["bbox"], [-180, -90, 180, 90])
        self.assertEqual(bbox.geom_bbox(source), data["bbox"])
        self.assertEqual(pico.todict(source, antimeridian_cutting=False)["bbox"], data["bbox"])

        def area(ring):
            return math.fsum(a[0]*b[1] - b[0]*a[1] for a, b in zip(ring, ring[1:])) / 2

        total = 0
        for (shell,) in data["coordinates"]:
            self.assertEqual(shell[0], shell[-1])
            self.assertTrue(all(abs(b[0] - a[0]) < 180 for a, b in zip(shell, shell[1:])))
            self.assertGreater(area(shell), 0)
            total += area(shell)
        self.assertAlmostEqual(total, abs(area(self.lifted)), places=7)

        # Compare all six shore crossings along each meridian with the source.
        # Each cut piece should retain the thin strip at the correct latitude.
        def crossings(ring, x):
            return [v + (x-u) * (b-v) / (a-u)
                    for (u, v), (a, b) in zip(ring, ring[1:]) if min(u, a) < x < max(u, a)]

        for lon in (-95, 95):
            expected = sorted(y for turn in range(4) for y in crossings(self.lifted, lon + turn*360))
            actual = sorted(y for (shell,) in data["coordinates"] for y in crossings(shell, lon))
            self.assertEqual(len(expected), 6)
            self.assertEqual(len(actual), 6)
            for a, b in zip(actual, expected):
                self.assertAlmostEqual(a, b)
        wire = pico.tostring(source, write_bbox=False)
        self.assertEqual(pico.tostring(pico.fromstring(wire).raw, write_bbox=False), wire)

    def test_spiral_with_holes_on_different_turns(self):
        # In continuous longitude the shell and the holes are parallelograms.
        # The long hole crosses the seam three times. The two small holes
        # occupy the same canonical longitudes on different turns.
        def band(west, east, lower, upper):
            stations = [west, *range(west + 90, east, 90), east]
            points = ([(x, x / 12 + lower) for x in stations] +
                      [(x, x / 12 + upper) for x in reversed(stations)])
            return [((x + 180) % 360 - 180, y) for x, y in points]

        shell = band(0, 1080, -50, -40)
        holes = [band(90, 990, -47, -45), band(30, 60, -44, -42),
                 band(750, 780, -44, -42)]
        expected_area = 1080 * 10 - 900 * 2 - 2 * 30 * 2
        for start, reverse in ((0, False), (10, True), (20, False)):
            rings = [shell[start:] + shell[:start], *holes]
            source = pico.Polygon([r[::-1] if reverse else r for r in rings])
            with self.subTest(start=start, reverse=reverse):
                data = pico.todict(source)
                self.assertEqual(data["type"], "MultiPolygon")
                parts = data["coordinates"]
                self.assertEqual(sum(len(part) - 1 for part in parts), 2)
                self.assertEqual(sum((x*v - y*u) / 2 for part in parts for ring in part
                                     for (x, y), (u, v) in zip(ring, ring[1:])), expected_area)
                # The midpoint of each small hole must be in a hole in the
                # corresponding strip. Their longitude is identical.
                for x in (45, 765):
                    latitude = x / 12 - 43
                    owners = [hole for part in parts for hole in part[1:]
                              if min(p[1] for p in hole) < latitude < max(p[1] for p in hole)]
                    self.assertEqual(len(owners), 1)
                    self.assertEqual({p[0] for p in owners[0]}, {30, 60})
                wire = pico.tostring(source, write_bbox=False)
                self.assertEqual(pico.tostring(pico.fromstring(wire).raw, write_bbox=False), wire)

    def test_sheared_polygons_preserve_point_membership(self):
        # (x, y) -> (x + k*y mod 360, y) is invertible on the cylinder.
        # It turns this notched rectangle and its hole into a many-turn test
        # polygon whose expected membership is known without clipping it.
        shell = [(-30, -40), (30, -40), (30, -20), (10, -20),
                 (10, -4), (30, -4), (30, 40), (-30, 40), (-30, -40)]
        hole = [(-8, 4), (-8, 16), (8, 16), (8, 4), (-8, 4)]

        def inside(ring, x, y):
            return sum((y0 > y) != (y1 > y) and x < x0 + (x1-x0)*(y-y0)/(y1-y0)
                       for (x0, y0), (x1, y1) in zip(ring, ring[1:])) % 2 == 1

        for k in (1, 9, -19):
            def longitude(x, y):
                return (x + k*y + 180) % 360 - 180

            def shear(ring):
                points = []
                for (x0, y0), (x1, y1) in zip(ring, ring[1:]):
                    steps = max(1, abs(y1 - y0) // 4)
                    for i in range(steps):
                        x, y = x0 + (x1-x0)*i/steps, y0 + (y1-y0)*i/steps
                        points.append((longitude(x, y), y))
                return points

            geometry = pico.Polygon([shear(shell), shear(hole)])
            data = pico.todict(geometry)
            parts = data["coordinates"] if data["type"] == "MultiPolygon" else [data["coordinates"]]
            for x in (-40.5, -24.5, -6.5, 6.5, 20.5, 40.5):
                for y in range(-45, 46, 8):
                    lon = longitude(x, y)
                    actual = any(inside(s, lon, y) and not any(inside(h, lon, y) for h in holes)
                                 for s, *holes in parts)
                    expected = (-30 < x < 30 and -40 < y < 40
                                and not (x > 10 and -20 < y < -4)
                                and not (-8 < x < 8 and 4 < y < 16))
                    self.assertEqual(actual, expected, (k, x, y))


class AntimerdianTests(unittest.TestCase):

    def assert_polygon_parts(self, result, expected):
        def canonical(ring):
            points = [tuple(p) for p in ring[:-1]]
            self.assertEqual(tuple(ring[0]), tuple(ring[-1]))
            self.assertEqual(len(points), len(set(p[:2] for p in points)))
            start = points.index(min(points))
            return tuple(points[start:] + points[:start])

        def canonical_parts(polygons):
            return sorted((canonical(shell), sorted(map(canonical, holes)))
                          for shell, *holes in polygons)

        self.assertEqual(canonical_parts(result.coordinates), canonical_parts(expected))
        self.assertEqual(pico.antimeridian.antimeridian_cut(result), result)

    def test_linestring_split(self):
        coords = [(172, 34), (178, 36), (-179, 37), (-177, 39)]
        # The dateline is two thirds of the way from (178, 36) to (-179, 37).
        east = (180, 36 + 2 / 3)
        west = (-180, 36 + 2 / 3)
        for path, end, start in [(coords, east, west), (coords[::-1], west, east)]:
            with self.subTest(path=path):
                res = pico.antimeridian.antimeridian_cut(pico.LineString(path))
                self.assertIsInstance(res, pico.MultiLineString)
                self.assertEqual(len(res.coordinates), 2)
                self.assertEqual(res.coordinates[0][-1], end)
                self.assertEqual(res.coordinates[1][0], start)

    def test_linestring_at_dateline(self):
        cases = [
            ([(180, 0), (-180, 10)], [[(180, 0), (180, 10)]]),
            ([(170, 0), (-180, 10)], [[(170, 0), (180, 10)]]),
            ([(180, 0), (-180, 1), (-170, 10)], [[(-180, 0), (-180, 1), (-170, 10)]]),
            ([(170, 0), (-180, 10), (170, 20)], [[(170, 0), (180, 10), (170, 20)]]),
            ([(170, 0), (-180, 10), (180, 15), (-170, 20)],
             [[(170, 0), (180, 10), (180, 15)], [(-180, 15), (-170, 20)]]),
        ]
        for path, expected in cases:
            with self.subTest(path=path):
                line = pico.LineString(path, crs=DEFAULTCRS)
                result = pico.antimeridian.antimeridian_cut(line)
                if len(expected) == 1:
                    self.assertIsInstance(result, pico.LineString)
                    self.assertEqual(result.coordinates, expected[0])
                else:
                    self.assertIsInstance(result, pico.MultiLineString)
                    self.assertEqual(result.coordinates, expected)
                self.assertEqual(result.crs, DEFAULTCRS)
                self.assertEqual(pico.antimeridian.antimeridian_cut(result), result)
                self.assertEqual(line.coordinates, path)

    def test_linestring_split_3d_bbox(self):
        line = pico.LineString([(170, 0.125, 10.125), (-175, 30.125, 40.125)])
        feature = pico.Feature(line, {})
        objects = [line, feature, pico.GeometryCollection([line]),
                   pico.FeatureCollection([feature])]
        expected_coordinates = [
            [[170, 0.1, 10.1], [180, 20.1, 30.1]],
            [[-180, 20.1, 30.1], [-175, 30.1, 40.1]],
        ]
        for obj in objects:
            with self.subTest(obj=type(obj).__name__):
                data = json.loads(pico.tostring(obj, precision=1))
                self.assertEqual(data["bbox"], [-180, 0.1, 10.1, 180, 30.1, 40.1])
                if isinstance(obj, pico.FeatureCollection):
                    data = data["features"][0]["geometry"]
                elif isinstance(obj, pico.GeometryCollection):
                    data = data["geometries"][0]
                elif isinstance(obj, pico.Feature):
                    data = data["geometry"]
                self.assertEqual(data["coordinates"], expected_coordinates)

    def test_rounded_dateline_fragment_collapses(self):
        path = [(170, 0), (-179.99999999, 30)]
        expected = [[170, 0], [180, 30]]
        line = pico.todict(pico.LineString(path), precision=6)
        self.assertEqual(line["type"], "LineString")
        self.assertEqual(line["coordinates"], expected)
        self.assertEqual(line["bbox"], [170, 0, 180, 30])

        other_path = [(10, 20), (10, 30)]
        multi = pico.todict(pico.MultiLineString([path, other_path]), precision=6)
        self.assertEqual(multi["type"], "MultiLineString")
        self.assertEqual(multi["coordinates"], [expected, [[10, 20], [10, 30]]])

    def test_polygon_split(self):
        res = pico.antimeridian.antimeridian_cut(
                pico.Polygon([[(172, -20), (-179, -20), (-177, -25), (172, -25), (172, -20)]])
                )
        self.assertTrue(isinstance(res, pico.MultiPolygon))
        self.assertEqual(len(res.coordinates), 2)

    def test_polygon_split_holes(self):
        shell = [(170, 0), (-170, 0), (-170, 10), (170, 10), (170, 0)]
        crossing = [(175, 2), (175, 8), (-175, 8), (-175, 2), (175, 2)]
        enclosed = [(-174, 3), (-174, 7), (-172, 7), (-172, 3), (-174, 3)]
        result = pico.antimeridian.antimeridian_cut(pico.Polygon([shell, crossing, enclosed]))
        self.assertIsInstance(result, pico.MultiPolygon)
        self.assert_polygon_parts(result, [
            [[(170, 0), (180, 0), (180, 2), (175, 2), (175, 8), (180, 8),
              (180, 10), (170, 10), (170, 0)]],
            [[(-180, 0), (-170, 0), (-170, 10), (-180, 10), (-180, 8), (-175, 8),
              (-175, 2), (-180, 2), (-180, 0)], enclosed],
        ])

    def test_concave_polygon_split(self):
        shell = [(170, 0), (-170, 0), (-170, 3), (175, 3),
                 (175, 7), (-170, 7), (-170, 10), (170, 10)]
        expected = [
            [[(170, 0), (180, 0), (180, 3), (175, 3), (175, 7), (180, 7),
              (180, 10), (170, 10), (170, 0)]],
            [[(-180, 0), (-170, 0), (-170, 3), (-180, 3), (-180, 0)]],
            [[(-180, 7), (-170, 7), (-170, 10), (-180, 10), (-180, 7)]],
        ]
        for ring in (shell, shell[::-1], shell[3:] + shell[:3]):
            result = pico.antimeridian.antimeridian_cut(pico.Polygon([ring]))
            self.assert_polygon_parts(result, expected)

    def test_polygon_seam_contacts(self):
        shell = [(170, 0), (-170, 0), (-170, 10), (170, 10), (170, 0)]
        west = [(170, 0), (180, 0), (180, 10), (170, 10), (170, 0)]
        east = [(-180, 0), (-170, 0), (-170, 10), (-180, 10), (-180, 0)]
        cases = [
            ([(175, 3), (175, 7), (180, 5), (175, 3)],
             [[west[:2] + [(180, 5)] + west[2:], [(175, 3), (175, 7), (180, 5), (175, 3)]],
              [east]]),
            ([(175, 3), (175, 7), (180, 7), (180, 3), (175, 3)],
             [[west[:2] + [(180, 3), (175, 3), (175, 7), (180, 7)] + west[2:]],
              [east[:-1] + [(-180, 7), (-180, 3), east[0]]]]),
        ]
        for hole, expected in cases:
            with self.subTest(hole=hole):
                result = pico.antimeridian.antimeridian_cut(pico.Polygon([shell, hole]))
                self.assert_polygon_parts(result, expected)

    def test_polygon_tangent_to_dateline(self):
        shell = [(170, 0), (-180, 5), (170, 10), (170, 0)]
        result = pico.antimeridian.antimeridian_cut(pico.Polygon([shell]))
        self.assertIsInstance(result, pico.Polygon)
        self.assertEqual(result.coordinates, [[(170, 0), (180, 5), (170, 10), (170, 0)]])

        shell = [(170, 0), (180, 0), (180, 10), (170, 10), (170, 0)]
        hole = [(175, 3), (175, 7), (-180, 5), (175, 3)]
        result = pico.antimeridian.antimeridian_cut(pico.Polygon([shell, hole]))
        self.assertIsInstance(result, pico.Polygon)
        self.assert_polygon_parts(pico.MultiPolygon([result.coordinates]), [
            [shell[:2] + [(180, 5)] + shell[2:], [(175, 3), (175, 7), (180, 5), (175, 3)]],
        ])

    def test_cut_nodes_hole_touching_the_middle_of_a_shell_edge(self):
        shell = [(160, 0), (-160, 0), (-160, 20), (160, 20)]
        hole = [(170, 20), (-170, 14), (174, 10)]
        # At (170,20) the hole touches the top edge of the shell. The cut
        # isolates the triangle above the hole even if the shell omits that
        # collinear vertex.
        expected = [
            [[(160, 0), (180, 0), (180, 11.5), (174, 10),
              (170, 20), (160, 20), (160, 0)]],
            [[(170, 20), (180, 17), (180, 20), (170, 20)]],
            [[(-180, 0), (-160, 0), (-160, 20), (-180, 20), (-180, 17),
              (-170, 14), (-180, 11.5), (-180, 0)]],
        ]
        for top in (shell, [*shell[:3], (170, 20), shell[3]]):
            source = pico.Polygon([top, hole])
            self.assert_polygon_parts(pico.antimeridian.antimeridian_cut(source), expected)
            wire = pico.tostring(source, write_bbox=False)
            self.assertEqual(pico.tostring(pico.fromstring(wire).raw, write_bbox=False), wire)

    def test_multipolygon_cut_preserves_dimensions_and_members(self):
        crossing = [[(175, 0, 10), (-175, 0, 30), (-175, 10, 50),
                     (175, 10, 30), (175, 0, 10)]]
        unchanged = [[(10, 10, 5), (11, 10, 5), (10, 11, 5), (10, 10, 5)]]
        geom = pico.MultiPolygon([crossing, unchanged], crs=DEFAULTCRS)
        result = pico.antimeridian.antimeridian_cut(geom)
        self.assertEqual(result.crs, DEFAULTCRS)
        self.assertEqual(result.coordinates[-1], unchanged)
        self.assert_polygon_parts(result, [
            [[(175, 0, 10), (180, 0, 20), (180, 10, 40), (175, 10, 30), (175, 0, 10)]],
            [[(-180, 0, 20), (-175, 0, 30), (-175, 10, 50), (-180, 10, 40), (-180, 0, 20)]],
            unchanged,
        ])
        feature = pico.Feature(geom, {"name": "test"}, id=1)
        data = json.loads(pico.tostring(feature))
        self.assertEqual(data["geometry"]["type"], "MultiPolygon")
        self.assertEqual(data["bbox"], [-180, 0, 5, 180, 11, 50])
        self.assertEqual(data["properties"], feature.properties)
        self.assertEqual(data["id"], feature.id)

    def test_polar_caps_round_trip_without_bbox(self):
        cases = [
            ([(0, 80), (120, 80), (-120, 81)], [-180, 80, 180, 90], (180, 80.5)),
            ([(0, -80), (-120, -80), (120, -81)], [-180, -90, 180, -80], (180, -80.5)),
        ]
        for shell, bounds, seam in cases:
            for start in range(len(shell)):
                with self.subTest(shell=shell, start=start):
                    polygon = pico.Polygon([shell[start:] + shell[:start]])
                    self.assertEqual(bbox.geom_bbox(polygon), bounds)
                    self.assertEqual(pico.todict(polygon, antimeridian_cutting=False)["bbox"], bounds)
                    result = pico.antimeridian.antimeridian_cut(polygon)
                    self.assertIsInstance(result, pico.Polygon)
                    ring = result.coordinates[0]
                    self.assertTrue(pico.orientation.is_counterclockwise(ring))
                    self.assertIn(seam, ring)
                    self.assertIn((-180, seam[1]), ring)
                    self.assertTrue(all(abs(a[0] - b[0]) < 180 for a, b in zip(ring, ring[1:])))
                    encoded = pico.tostring(polygon, write_bbox=False)
                    self.assertNotIn("bbox", json.loads(encoded))
                    decoded = pico.fromstring(encoded).raw
                    self.assertEqual(pico.tostring(decoded, write_bbox=False), encoded)
                    self.assertEqual(pico.todict(decoded)["bbox"], bounds)

    def test_polar_cap_direction_survives_reading_uncut_coordinates(self):
        shell = [(0, 81), (120, 80), (-120, 80), (0, 81)]
        for ring, bounds in ((shell, [-180, 80, 180, 90]),
                             (shell[::-1], [-180, -90, 180, 81])):
            data = {"type": "Polygon", "coordinates": [ring]}
            for geom in (pico.fromdict(data).raw, pico.fromstring(json.dumps(data)).raw):
                self.assertEqual(pico.todict(geom)["bbox"], bounds)

    def test_polar_cap_with_a_pole_winding_hole(self):
        shell = [(0, 80), (120, 80), (-120, 80), (0, 80)]
        hole = [(0, 85), (-120, 85), (120, 85), (0, 85)]
        polygon = pico.Polygon([shell, hole])
        result = pico.antimeridian.antimeridian_cut(polygon)
        expected = [[(-180, 80), (-120, 80), (0, 80), (120, 80), (180, 80),
                     (180, 85), (120, 85), (0, 85), (-120, 85), (-180, 85), (-180, 80)]]
        self.assert_polygon_parts(pico.MultiPolygon([result.coordinates]), [expected])
        for cutting in (None, False):
            data = pico.todict(polygon, antimeridian_cutting=cutting, precision=2)
            self.assertEqual(data["bbox"], [-180, 80, 180, 85])

    def test_polar_cap_with_seam_crossing_and_pole_touching_holes(self):
        shell = [(0, 80), (120, 80), (-120, 80)]
        crossing = [(175, 83), (175, 87), (-175, 87), (-175, 83)]
        touching = [(10, 85), (10, 90), (20, 90), (20, 85)]
        result = pico.antimeridian.antimeridian_cut(pico.Polygon([shell, crossing, touching]))
        expected = [[(0, 80), (120, 80), (180, 80), (180, 83), (175, 83),
                     (175, 87), (180, 87), (180, 90), (60, 90), (20, 90),
                     (20, 85), (10, 85), (10, 90), (-60, 90), (-180, 90),
                     (-180, 87), (-175, 87), (-175, 83), (-180, 83), (-180, 80),
                     (-120, 80), (0, 80)]]
        self.assert_polygon_parts(pico.MultiPolygon([result.coordinates]), [expected])

    def test_polar_cap_defines_the_same_parts_after_ring_rotation(self):
        shell = [(0, 75), (100, 73), (170, 69), (-170, 73), (175, 80),
                 (-165, 84), (-115, 80)]
        expected = [
            [[(0, 75), (100, 73), (170, 69), (180, 71), (180, 77 + 2/3),
              (175, 80), (180, 81), (180, 90), (60, 90), (-60, 90), (-180, 90),
              (-180, 81), (-165, 84), (-115, 80), (0, 75)]],
            [[(-180, 71), (-170, 73), (-180, 77 + 2/3), (-180, 71)]],
        ]
        for start in range(len(shell)):
            with self.subTest(start=start):
                result = pico.antimeridian.antimeridian_cut(pico.Polygon([shell[start:] + shell[:start]]))
                self.assert_polygon_parts(result, expected)

    def test_polar_cap_in_multipolygon_keeps_supplied_elevations(self):
        cap = [[(0, 80, 1), (120, 80, 10), (-120, 80, 20)]]
        other = [[(0, 0), (1, 0), (1, 1), (0, 0)]]
        geom = pico.MultiPolygon([cap, other])
        data = pico.todict(geom)
        self.assertEqual(data["bbox"], [-180, 0, 1, 180, 90, 20])
        self.assertEqual(data["coordinates"][1], other)
        ring = data["coordinates"][0][0]
        self.assertIn((180, 80, 15), ring)
        self.assertIn((-180, 80, 15), ring)
        self.assertTrue(all(len(point) == 2 for point in ring if point[1] == 90))

    def test_world_frame_preserves_area_elevation_and_holes(self):
        frame = [(-180, -90, 0), (180, -90, 36), (180, 90, 72), (-180, 90, 108)]
        hole = [(-10, -5), (-10, 5), (10, 5), (10, -5), (-10, -5)]
        expected = [frame[0], (-60, -90, 12), (60, -90, 24), frame[1],
                    frame[2], (60, 90, 84), (-60, 90, 96), frame[3], frame[0]]
        for sense in (frame, frame[::-1]):
            for start in range(4):
                with self.subTest(sense=sense, start=start):
                    source = pico.Polygon([sense[start:] + sense[:start], hole])
                    cut = pico.antimeridian.antimeridian_cut(source)
                    self.assertIsInstance(cut, pico.Polygon)
                    self.assert_polygon_parts(pico.MultiPolygon([cut.coordinates]), [[expected, hole]])
                    self.assertEqual(pico.todict(source)["bbox"], [-180, -90, 0, 180, 90, 108])
                    wire = pico.tostring(source, write_bbox=False)
                    self.assertEqual(pico.tostring(pico.fromstring(wire).raw, write_bbox=False), wire)
                    self.assertEqual(len(source.coordinates[0]), 5)

    def test_world_frame_with_intermediate_vertices(self):
        frame = [(0, -90), (180, -90), (180, 10), (180, 90), (170, 90, 1),
                 (-180, 90), (-180, -90), (0, -90)]
        ring = pico.todict(pico.Polygon([frame]))["coordinates"][0]
        self.assertEqual(ring, [(0, -90), (60, -90), (180, -90), (180, 10),
                                (180, 90), (170, 90, 1), (60, 90), (-60, 90),
                                (-180, 90), (-180, -90), (-60, -90), (0, -90)])
        # Every edge is at or below 180 degrees, including on the first save.
        split = [(-180, -90), (0, -90), (180, -90), (180, 90), (0, 90), (-180, 90)]
        result = pico.todict(pico.Polygon([split]))["coordinates"][0]
        self.assertTrue(all(abs(a[0] - b[0]) < 180 for a, b in zip(result, result[1:])))

    def test_world_frame_with_crossing_hole(self):
        frame = [(-180, -90), (180, -90), (180, 0, 999), (180, 90), (-180, 90)]
        crossing = [(175, -5, 10), (175, 5, 30), (-175, 5, 50), (-175, -5, 70)]
        interior = [(-90, -2), (-90, 2), (90, 2), (90, -2), (-90, -2)]
        boundary = [(-180, -90), (-60, -90), (60, -90), (180, -90),
                    (180, -5, 40), (175, -5, 10), (175, 5, 30), (180, 5, 40),
                    (180, 90), (60, 90), (-60, 90), (-180, 90),
                    (-180, 5, 40), (-175, 5, 50), (-175, -5, 70), (-180, -5, 40),
                    (-180, -90)]
        for vertices in (crossing, crossing[::-1]):
            for i in range(len(vertices)):
                hole = vertices[i:] + vertices[:i]
                source = pico.Polygon([frame, hole, interior])
                cut = pico.antimeridian.antimeridian_cut(source)
                self.assertIsInstance(cut, pico.Polygon)
                self.assert_polygon_parts(pico.MultiPolygon([cut.coordinates]), [[boundary, interior]])
                self.assertEqual(pico.todict(source)["bbox"], [-180, -90, 10, 180, 90, 70])
                wire = pico.tostring(source, write_bbox=False)
                self.assertEqual(pico.tostring(pico.fromstring(wire).raw, write_bbox=False), wire)
                self.assertEqual(len(pico.todict(source, antimeridian_cutting=False)["coordinates"]), 3)

    def test_world_frame_with_concave_crossing_hole(self):
        frame = [(-180, -90), (180, -90), (180, 90), (-180, 90)]
        hole = [(170, -10), (-165, -10), (-165, 10), (170, 10),
                (170, 5), (-170, 5), (-170, -5), (170, -5)]
        source = pico.Polygon([frame, hole])
        cut = pico.antimeridian.antimeridian_cut(source)
        self.assertIsInstance(cut, pico.MultiPolygon)
        areas = [sum(a[0]*b[1] - a[1]*b[0] for a, b in zip(ring, ring[1:])) / 2
                 for (ring,) in cut.coordinates]
        self.assertEqual(sorted(areas), [100, 64400])
        self.assertEqual(pico.todict(source)["bbox"], [-180, -90, 180, 90])
        self.assertEqual(pico.antimeridian.antimeridian_cut(cut), cut)

    def test_world_frame_holes_can_remove_either_pole(self):
        frame = [(-180, -90), (180, -90), (180, 90), (-180, 90)]
        north = [(0, 75), (-120, 80), (120, 75)]
        south = [(0, -70), (120, -69), (-120, -69)]
        crossing = [(175, -5), (175, 5), (-175, 5), (-175, -5)]
        for holes, bounds in (([north], [-180, -90, 180, 80]),
                              ([south], [-180, -70, 180, 90]),
                              ([north, south, crossing], [-180, -70, 180, 80])):
            source = pico.Polygon([frame, *holes])
            for cutting in (None, True, False):
                self.assertEqual(pico.todict(source, antimeridian_cutting=cutting)["bbox"], bounds)
            self.assertEqual(bbox.geom_bbox(source), bounds)
            wire = pico.tostring(source, write_bbox=False)
            self.assertEqual(pico.tostring(pico.fromstring(wire).raw, write_bbox=False), wire)
        other = [[(0, 82), (5, 82), (5, 85)]]
        multi = pico.MultiPolygon([[frame, north, south], other])
        for cutting in (None, False):
            self.assertEqual(pico.todict(multi, antimeridian_cutting=cutting)["bbox"], [-180, -70, 180, 85])

    def test_full_width_band_and_literal_cap_hole(self):
        def frame(south, north):
            return [(-180, south), (180, south), (180, north), (-180, north)]

        for shell, hole, bounds in ((frame(10, 60), None, [-180, 10, 180, 60]),
                                    (frame(10, 60), frame(40, 60), [-180, 10, 180, 40]),
                                    (frame(-90, 90), [(-180, 90), (-60, 90), (60, 90), (180, 90),
                                                      (180, 70), (70, 60), (-70, 65), (-180, 70)],
                                     [-180, -90, 180, 70]),
                                    ([(0, 10), (120, 10), (-120, 10)], frame(30, 90),
                                     [-180, 10, 180, 30])):
            source = pico.Polygon([shell, hole] if hole else [shell])
            with self.subTest(bounds=bounds):
                self.assertEqual(bbox.geom_bbox(source), bounds)
                self.assertEqual(pico.todict(source)["bbox"], bounds)
                self.assertEqual(pico.todict(source, antimeridian_cutting=False)["bbox"], bounds)
                wire = pico.tostring(source, write_bbox=False)
                self.assertEqual(pico.tostring(pico.fromstring(wire).raw, write_bbox=False), wire)

    def test_world_frame_with_holes_crossing_the_seam_at_both_poles(self):
        frame = [(-180, -90), (180, -90), (180, 90), (-180, 90)]
        top = [(175, 85), (175, 90), (-175, 90), (-175, 85)]
        bottom = [(170, -85), (-170, -85), (-170, -90), (170, -90)]
        source = pico.Polygon([frame, top, bottom])
        boundary = [(-180, -85), (-170, -85), (-170, -90), (-60, -90),
                    (60, -90), (170, -90), (170, -85), (180, -85),
                    (180, 85), (175, 85), (175, 90), (60, 90), (-60, 90),
                    (-175, 90), (-175, 85), (-180, 85), (-180, -85)]
        cut = pico.antimeridian.antimeridian_cut(source)
        self.assertIsInstance(cut, pico.Polygon)
        self.assert_polygon_parts(pico.MultiPolygon([cut.coordinates]), [[boundary]])

    def test_winding_shell_with_one_pole_contact(self):
        for sign in (1, -1):
            shell = [(0, -90 * sign), (120 * sign, 0), (-120 * sign, 0)]
            for reverse in (False, True):
                vertices = shell[::-1] if reverse else shell
                for start in range(3):
                    with self.subTest(sign=sign, reverse=reverse, start=start):
                        ring = vertices[start:] + vertices[:start]
                        wire = json.dumps({"type": "Polygon", "coordinates": [ring + ring[:1]]})
                        source = pico.fromstring(wire).raw
                        cut = pico.todict(source)
                        bounds = [-180, -90, 180, 90]
                        if reverse:
                            bounds[3 if sign == 1 else 1] = 0
                        self.assertEqual(cut["bbox"], bounds)
                        self.assertEqual(bbox.geom_bbox(source), bounds)
                        self.assertEqual(pico.todict(source, antimeridian_cutting=False)["bbox"], bounds)
                        self.assertEqual(cut["type"], "MultiPolygon" if reverse else "Polygon")
                        parts = cut["coordinates"] if reverse else [cut["coordinates"]]
                        twice_area = sum(a[0] * b[1] - a[1] * b[0] for (boundary,) in parts
                                         for a, b in zip(boundary, boundary[1:]))
                        self.assertEqual(twice_area, 2 * (21600 if reverse else 43200))
                        encoded = pico.tostring(source, write_bbox=False)
                        self.assertEqual(pico.tostring(pico.fromstring(encoded).raw, write_bbox=False), encoded)

    def test_world_frame_recognition_requires_one_perimeter_traversal(self):
        a, b, c, d = (-180, -90), (180, -90), (180, 90), (-180, 90)
        for ring in ([a, b, c, d, a, b, c, d, a], [a, b, c, b, c, d, a], [a, b, d, c, a]):
            with self.subTest(ring=ring):
                self.assertIsNone(LongitudeFrame.from_ring(ring))
        self.assertEqual(LongitudeFrame.from_ring([a, b, c, d, a]), LongitudeFrame(-90, 90))
        self.assertEqual(LongitudeFrame.from_ring([a, b, c, (-160, 80), d, a]), LongitudeFrame(-90, None))

    def test_isolated_contact_at_the_antimeridian(self):
        shell = [(180, -90, 7), (-180, -90, 7), (-60, 0, 10), (60, 0, 16)]
        for start in range(len(shell)):
            geom = pico.MultiPolygon([[shell[start:] + shell[:start]]])
            data = pico.todict(geom)
            self.assertEqual(data["bbox"], [-180, -90, 7, 180, 90, 16])
            ring = data["coordinates"][0][0]
            self.assertIn((180, -90, 7), ring)
            self.assertIn((-180, -90, 7), ring)

    def test_world_and_pole_contact_with_mixed_coordinate_types(self):
        for ring in ([(Decimal(-180), -90.0), (180.0, -90), (180, 90), (-180.0, 90)],
                     [(Decimal(0), -90.0), (120.0, 0), (-120, 0)]):
            source = pico.Polygon([ring])
            self.assertEqual(json.loads(pico.tostring(source))["bbox"], [-180, -90, 180, 90])

        with localcontext() as ctx:
            ctx.prec = 3
            near = Decimal("89.9999")
            source = pico.Polygon([[(0, 90), (120, near), (-120, 0)]])
            self.assertEqual(pico.todict(source)["bbox"], [-180, 0, 180, 90])
            band = [(-180, -90), (180, -90), (180, near), (-180, near)]
            self.assertEqual(pico.todict(pico.Polygon([band]))["bbox"], [-180, -90, 180, near])
        near = Decimal("89.99999999999999999999999999999")
        with self.assertRaisesRegex(ValueError, "rounds onto the seam or a pole"):
            pico.todict(pico.Polygon([[(0, 90), (120, near), (-120, 0)]]))

    def test_extracted_pole_contact_uses_projected_winding(self):
        ring = [(0, -90), (-120, 0), (120, 0), (0, -90)]
        projected = {"type": "name", "properties": {"name": "EPSG:3857"}}
        for cls, coordinates in ((pico.Polygon, [ring]), (pico.MultiPolygon, [[ring]])):
            local = cls(coordinates)
            coll = GeoJSON(pico.GeometryCollection([local], projected))
            self.assertEqual(next(coll.extract(cls)), cls(coordinates, projected))
            self.assertEqual(local.coordinates, coordinates)
            self.assertIsNone(local.crs)

    def test_polar_cut_preserves_large_floating_point_elevations(self):
        for ring in ([(-180, -90), (180, -90), (180, 90), (-180, 90)],
                     [(0, -90), (120, 0), (-120, 0)]):
            for height in (1e20, -1e20):
                with self.subTest(ring=ring, height=height):
                    source = pico.Polygon([[(*xy, height) for xy in ring]])
                    wire = pico.tostring(source)
                    decoded = json.loads(wire)
                    self.assertEqual(decoded["bbox"], [-180, -90, height, 180, 90, height])
                    self.assertTrue(all(p[2] == height for p in decoded["coordinates"][0]
                                        if len(p) == 3))
                    self.assertEqual(pico.tostring(pico.fromstring(wire).raw), wire)
            source = pico.Polygon([[(*xy, 10**20) for xy in ring]])
            with self.assertRaises(TypeError):
                pico.tostring(source)
            precise = Decimal(10**20 + 1)
            source = pico.Polygon([[(*xy, precise) for xy in ring]])
            self.assertEqual(pico.todict(source)["bbox"][2], precise)
            self.assertEqual(json.loads(pico.tostring(source))["bbox"][2], float(precise))
        crossing = [(175, 0), (-175, 0), (-175, 5), (175, 5)]
        for exact in (Fraction(10**400 + 1), Decimal(10**20 + 1)):
            source = pico.Polygon([[(*xy, exact) for xy in crossing]])
            self.assertEqual(pico.todict(source)["bbox"], [-180, 0, exact, 180, 5, exact])

    def test_winding_hole_with_one_pole_contact(self):
        shell = [(0, -40), (120, -40), (-120, -40)]
        hole = [(0, 90), (-120, 20), (120, 20)]
        source = pico.Polygon([shell, hole])
        data = pico.todict(source)
        self.assertEqual(data["type"], "Polygon")
        self.assertEqual(data["bbox"], [-180, -40, 180, 90])
        boundary, = data["coordinates"]
        area = sum(a[0] * b[1] - a[1] * b[0] for a, b in zip(boundary, boundary[1:])) / 2
        self.assertEqual(area, 30000)
        self.assertEqual(pico.todict(source, antimeridian_cutting=False)["bbox"], data["bbox"])

    def test_cut_winding_rings_with_pole_contacts_and_half_turns(self):
        # Each boundary is a graph of latitude against eastward longitude.
        # Integrating the trapezoids above the graph gives its north cap.
        for vertices in ([(0, 90), (120, 90), (240, 80)],
                         [(0, 90), (90, 70), (170, 90), (240, 80)],
                         [(0, -90), (120, 90), (240, 0)],
                         [(-100, 10), (-80, 0), (100, 0)]):
            closed = vertices + [(vertices[0][0] + 360, vertices[0][1])]
            cap = sum((u-x) * (90 - (v+y)/2) for (x, y), (u, v) in zip(closed, closed[1:]))
            shell = [((x + 180) % 360 - 180, y) for x, y in vertices]
            for ring, expected in ((shell, cap), (shell[::-1], 64800 - cap)):
                for start in range(len(ring)):
                    source = pico.Polygon([ring[start:] + ring[:start]])
                    with self.subTest(shell=vertices, expected=expected, start=start):
                        data = pico.todict(source)
                        parts = (data["coordinates"] if data["type"] == "MultiPolygon"
                                 else [data["coordinates"]])
                        self.assertAlmostEqual(sum((x*v - y*u)/2 for (boundary,) in parts
                                                   for (x, y), (u, v) in zip(boundary, boundary[1:])),
                                               expected, places=8)
                        wire = pico.tostring(source, write_bbox=False)
                        self.assertEqual(pico.tostring(pico.fromstring(wire).raw, write_bbox=False),
                                         wire)

    def test_reject_ring_winding_twice(self):
        shell = [(0, 80), (120, 80), (-120, 80), (0, 81), (120, 81), (-120, 81)]
        polygon = pico.Polygon([shell])
        with self.assertRaisesRegex(ValueError, "winds more than once"):
            pico.todict(polygon)

    def test_polygon_cut_keeps_adjacent_seam_intersections_distinct(self):
        shell = [(100, 39), (-179.99999999999997, 40), (100, 41), (100, 39)]
        source = pico.Polygon([shell])
        data = pico.todict(source)
        self.assertEqual(data["type"], "MultiPolygon")
        cuts = [{p[1] for p in ring if abs(p[0]) == 180} for (ring,) in data["coordinates"]]
        self.assertEqual(cuts[0], cuts[1])
        self.assertEqual(len(cuts[0]), 2)
        self.assertTrue(any(shell[1] in ring for (ring,) in data["coordinates"]))
        wire = pico.tostring(source, write_bbox=False)
        self.assertEqual(pico.tostring(pico.fromstring(wire).raw, write_bbox=False), wire)

    def test_multipolygon_preserves_disjoint_seam_intervals(self):
        # These triangles meet only at the eastern tip. The four intersections
        # are distinct in exact arithmetic but all round to the same float.
        tip = (math.nextafter(-180, 0), 40)
        triangles = [[[(100, y), tip, (100, y + 1)]] for y in (36, 38)]
        source = pico.MultiPolygon(triangles)
        data = pico.todict(source)
        self.assertEqual(len(data["coordinates"]), 4)
        east = [r for (r,) in data["coordinates"] if tip in r]
        self.assertEqual(len(east), 2)
        intervals = sorted(sorted({y for x, y in r if x == -180}) for r in east)
        self.assertEqual([len(i) for i in intervals], [2, 2])
        self.assertLess(intervals[0][1], intervals[1][0])
        wire = pico.tostring(source, write_bbox=False)
        self.assertEqual(pico.tostring(pico.fromstring(wire).raw, write_bbox=False), wire)

    def test_line_crossing_near_180_degree_threshold(self):
        a = 179.99999999999997
        for b, crosses in ((a - 180, False), (-2e-14, False), (-3e-14, True),
                           (Decimal("-3e-14"), True)):
            line = [(a, 0), (b, 0)]
            for reverse in (False, True):
                with self.subTest(b=b, reverse=reverse):
                    points = line[::-1] if reverse else line
                    data = pico.todict(pico.LineString(points), write_bbox=False)
                    if crosses:
                        seam = -180 if reverse else 180
                        self.assertEqual(data, {"type": "MultiLineString", "coordinates": [
                            [points[0], (seam, 0)], [(-seam, 0), points[1]]]})
                    else:
                        self.assertEqual(data, {"type": "LineString", "coordinates": points})

    def test_line_crossing_interpolates_mixed_decimal_and_float_positions(self):
        line = [(Decimal("175"), 2.0, 20), (-165.0, Decimal("10"), 60)]
        data = pico.todict(pico.LineString(line), write_bbox=False)
        self.assertEqual(data["coordinates"], [
            [line[0], (180, 4, 30)], [(-180, 4, 30), line[1]]])

    def test_polygon_crossing_near_180_degree_threshold(self):
        a, b = 179.99999999999997, -3e-14
        shell = [(a, 10), (b, 10), (b, 20), (a, 20), (a, 10)]
        result = pico.antimeridian.antimeridian_cut(pico.Polygon([shell]))
        self.assertIsInstance(result, pico.MultiPolygon)
        self.assert_polygon_parts(result, [
            [[(a, 10), (180, 10), (180, 20), (a, 20), (a, 10)]],
            [[(-180, 10), (b, 10), (b, 20), (-180, 20), (-180, 10)]],
        ])

    def test_multilinestring_split(self):
        res = pico.antimeridian.antimeridian_cut(
                pico.MultiLineString(
                            [[(172, 34), (178, 36), (-179, 37), (-177, 39)],
                             [(172, -34), (178, -36), (-179, -37), (-177, -39)]])
                )
        self.assertEqual(len(res.coordinates), 4)

    def test_featurecollection_split(self):
        res = pico.antimeridian.antimeridian_cut(
                pico.FeatureCollection([
                    pico.Feature(
                        pico.LineString([(172, 34), (178, 36), (-179, 37), (-177, 39)]),
                        {"desc": "a linestring spanning the dateline"}),
                    pico.Feature(
                        pico.Point((1,2)),
                        {"desc": "a single point"}),
                    pico.Feature(
                        pico.GeometryCollection([
                            pico.Polygon([[(178, 3), (-178, 5), (-178, 7), (178, 5), (178, 3)]]),
                            pico.LineString([(172, -34), (178, -36), (-179, -37), (-177, -39)])]),
                        {"desc": "a geometry collection containing a polygon and a linestring"})
                    ]))
        self.assertEqual(type(res).__name__, "FeatureCollection")
        self.assertEqual(len(res.features), 3)
        self.assertEqual(type(res.features[0].geometry).__name__,
                         "MultiLineString")
        self.assertEqual(type(res.features[2].geometry).__name__,
                         "GeometryCollection")
        self.assertEqual(type(res.features[2].geometry.geometries[0]).__name__,
                         "MultiPolygon")

class OrientationTests(unittest.TestCase):

    def test_isccw(self):
        self.assertTrue(pico.orientation.is_counterclockwise(
            [(0, 0), (1, 0), (1, 1), (0, 1), (0, 0)]))

        self.assertFalse(pico.orientation.is_counterclockwise(
            [(0, 0), (0, 1), (1, 1), (1, 0), (0, 0)]))

    def test_winding_with_consecutive_repeated_vertices(self):
        vertices = [(0, 0, 1), (0, 0, 2), (2, 0, 1), (2, 2, 1), (0, 2, 1)]
        for start in range(len(vertices)):
            with self.subTest(start=start):
                rotated = vertices[start:] + vertices[:start]
                ring = [*rotated, rotated[0]]
                self.assertTrue(pico.orientation.is_counterclockwise(ring))
                self.assertFalse(pico.orientation.is_counterclockwise(ring[::-1]))
        self.assertFalse(pico.orientation.is_counterclockwise([(0, 0)] * 4))

    def test_polygon_winding_preserves_repeated_vertices(self):
        shell = [(0, 0), (0, 0), (4, 0), (4, 4), (0, 4), (0, 0)]
        hole = [(1, 1), (1, 1), (3, 1), (3, 3), (1, 3), (1, 1)]
        expected = [shell, hole[::-1]]
        self.assertEqual(pico.Polygon([shell, hole]).coordinates, expected)
        self.assertEqual(pico.MultiPolygon([[shell, hole]]).coordinates, [expected])

class BboxTests(unittest.TestCase):

    def test_supplied_bounds_can_differ_from_the_tight_fiji_bounds(self):
        points = [[177, -20], [-178, -16]]
        for box in ([177, -20, -178, -16], [176, -21, -177, -15], [-178, -20, 177, -16]):
            source = {"type": "MultiPoint", "coordinates": points, "bbox": box}
            for read in (pico.fromdict(source), pico.fromstring(json.dumps(source))):
                with self.subTest(box=box):
                    obj = read.raw
                    self.assertEqual(pico.todict(obj), source)
                    self.assertEqual(json.loads(pico.tostring(obj)), source)
                    self.assertEqual(bbox.geom_bbox(obj), [177, -20, -178, -16])
                    self.assertNotIn("bbox", pico.todict(obj, write_bbox=False))

    def test_nested_supplied_bounds_are_independent(self):
        point = {"type": "Point", "coordinates": [1, 2, 3], "bbox": [0, 1, 2, 2, 3, 4]}
        geometry = {"type": "GeometryCollection", "geometries": [point],
                    "bbox": [-1, 0, 1, 3, 4, 5]}
        feature = {"type": "Feature", "geometry": geometry, "properties": {},
                   "bbox": [-2, -1, 0, 4, 5, 6]}
        source = {"type": "FeatureCollection", "features": [feature], "bbox": [-3, -2, -1, 5, 6, 7]}
        for read in (pico.fromdict(source), pico.fromfile(io.StringIO(json.dumps(source)))):
            obj = read.raw
            self.assertEqual(pico.todict(obj), source)
            self.assertEqual(pico.todict(obj.features[0]), feature)
            self.assertNotIn('"bbox"', pico.tostring(obj, write_bbox=False))
            obj.features[0].geometry.geometries[0].coordinates = [2, 2, 3]
            result = pico.todict(obj)
            member = result["features"][0]
            for part in (result, member, member["geometry"], member["geometry"]["geometries"][0]):
                self.assertEqual(part["bbox"], [2, 2, 3, 2, 2, 3])

    def test_input_and_output_bounds_are_not_aliased(self):
        source = {"type": "Point", "coordinates": [1, 2], "bbox": [0, 0, 5, 5]}
        obj = pico.fromdict(source).raw
        source["bbox"][0] = -5
        pico.todict(obj)["bbox"][1] = -10
        self.assertEqual(pico.todict(obj)["bbox"], [0, 0, 5, 5])

    def test_property_changes_preserve_bounds_and_geometry_changes_recompute_them(self):
        point = {"type": "Point", "coordinates": [1, 2]}
        feature = {"type": "Feature", "geometry": point, "properties": {}, "bbox": [0, 0, 5, 5]}
        source = {"type": "FeatureCollection", "features": [feature], "bbox": [-1, -1, 6, 6]}
        parsed = pico.fromdict(source)
        edited = parsed.map_features(lambda f: f.map_properties(lambda _: {"name": "A"}))
        self.assertEqual(pico.todict(edited.raw),
                         {**source, "features": [{**feature, "properties": {"name": "A"}}]})
        moved = edited.raw.map(lambda f: f.map_geometry(lambda _: pico.Point((3, 4))))
        result = pico.todict(moved)
        self.assertEqual(result["bbox"], [3, 4, 3, 4])
        self.assertEqual(result["features"][0]["bbox"], [3, 4, 3, 4])
        self.assertEqual(pico.todict(parsed.raw), source)

    def test_wrapped_bounds_are_rechecked_even_when_extrema_are_unchanged(self):
        source = {"type": "MultiPoint", "coordinates": [[177, -20], [-178, -16], [178, -18]],
                  "bbox": [176, -21, -177, -15]}
        obj = pico.fromdict(source).raw
        obj.coordinates[2][0] = 0
        self.assertEqual(pico.todict(obj)["bbox"], bbox.geom_bbox(obj))
        self.assertNotEqual(pico.todict(obj)["bbox"], source["bbox"])

    def test_recompute_after_transform_rounding_or_coordinate_edit(self):
        source = {"type": "Point", "coordinates": [1.1, 2.2], "bbox": [0, 0, 5, 5]}
        obj = pico.fromdict(source).raw
        self.assertEqual(pico.todict(obj.transform(lambda p: (2, 3)))["bbox"], [2, 3, 2, 3])
        self.assertEqual(pico.todict(obj, precision=0)["bbox"], [1, 2, 1, 2])
        self.assertEqual(pico.todict(obj)["bbox"], source["bbox"])
        obj.coordinates[0] = 4
        self.assertEqual(pico.todict(obj)["bbox"], [4, 2.2, 4, 2.2])

    def test_unusable_bounds_fall_back_to_computed_bounds(self):
        for box in (None, {}, "1234", [1, 2], [0, 0, 0, 3, 4, 5], [0, 0, 1, 2, 3],
                    [0, False, 3, 4], [0, 0, "3", 4], [0, 0, math.inf, 4], [math.nan, 0, 3, 4],
                    [Decimal("sNaN"), 0, 3, 4], [0, 0, 2**64, 4],
                    [0, 3, 4, 1], [0, 0, 4, 91], [-200, 0, 4, 4], [3, 0, 4, 4]):
            with self.subTest(box=box):
                obj = pico.fromdict({"type": "Point", "coordinates": [1, 2], "bbox": box}).raw
                self.assertEqual(pico.todict(obj)["bbox"], [1, 2, 1, 2])

    def test_supplied_bounds_must_contain_whole_paths_and_all_axes(self):
        source = {"type": "LineString", "coordinates": [[177, -20, 1], [-178, -16, 2]],
                  "bbox": [176, -21, 0, -177, -15, 3]}
        line = pico.fromdict(source).raw
        self.assertEqual(pico.todict(line, antimeridian_cutting=False)["bbox"],
                         [-178, -20, 1, 177, -16, 2])
        cut = pico.todict(line)
        self.assertEqual(cut["bbox"], [-180, -20, 1, 180, -16, 2])
        split = {**cut, "bbox": source["bbox"]}
        self.assertEqual(pico.todict(pico.fromdict(split).raw), split)
        split["bbox"] = [176, -21, 0, -177, -15, 1]
        self.assertEqual(pico.todict(pico.fromdict(split).raw), cut)

    def test_projected_bounds_use_linear_axes(self):
        crs = {"type": "name", "properties": {"name": "EPSG:3857"}}
        source = {"type": "MultiPoint", "coordinates": [[177, -20], [-178, -16]],
                  "bbox": [-200, -300, 200, 300]}
        obj = pico.fromdict(source, defaultcrs=crs).raw
        self.assertEqual(pico.todict(obj, write_crs=False), source)
        source["bbox"] = [176, -21, -177, -15]
        obj = pico.fromdict(source, defaultcrs=crs).raw
        self.assertEqual(pico.todict(obj)["bbox"], [-178, -20, 177, -16])

    def test_supplied_bounds_must_include_enclosed_poles(self):
        cap = {"type": "Polygon", "coordinates": [[[0, 80], [120, 80], [-120, 81], [0, 80]]]}
        padded = [-180, 75, 180, 90]
        for box, expected in ((padded, padded), ([-130, 75, 130, 89], [-180, 80, 180, 90])):
            obj = pico.fromdict({**cap, "bbox": box}).raw
            for cut in (False, True):
                self.assertEqual(pico.todict(obj, antimeridian_cutting=cut)["bbox"], expected)

    def test_no_supplied_bounds_for_missing_or_collapsed_geometry(self):
        for source in ({"type": "Feature", "geometry": None, "properties": {}},
                       {"type": "FeatureCollection", "features": []},
                       {"type": "GeometryCollection", "geometries": []},
                       {"type": "Polygon", "coordinates": [[[0, 0], [.1, 0], [0, .1], [0, 0]]]}):
            obj = pico.fromdict({**source, "bbox": [-1, -1, 1, 1]}).raw
            self.assertNotIn("bbox", pico.todict(obj, precision=0))

    def test_pole_touching_slice_keeps_its_longitude_bounds(self):
        polygon = pico.Polygon([[(-20, 80), (30, 80), (5, 90), (-20, 80)]])
        self.assertEqual(pico.todict(polygon)["bbox"], [-20, 80, 30, 90])
        self.assertEqual(pico.todict(polygon, antimeridian_cutting=False)["bbox"], [-20, 80, 30, 90])

    def test_polar_bbox_respects_inherited_crs_even_when_omitted(self):
        shell = [(0, 81), (120, 80), (-120, 80), (0, 81)]
        crs = {"type": "name", "properties": {"name": "EPSG:3857"}}
        projected = pico.Polygon([shell], crs)
        self.assertEqual(projected.coordinates, [shell[::-1]])
        collection = pico.FeatureCollection([
            pico.Feature(pico.GeometryCollection([pico.Polygon([shell])]), None),
            pico.Feature(pico.GeometryCollection([], DEFAULTCRS), None),
        ], crs)
        self.assertEqual(bbox.feature_collection_bbox(collection), [-120, 80, 120, 81])
        for cutting in (None, False):
            data = pico.todict(collection, write_crs=False, antimeridian_cutting=cutting)
            self.assertEqual(data["bbox"], [-120, 80, 120, 81])
            self.assertEqual(data["features"][0]["geometry"]["geometries"][0]["coordinates"],
                             projected.coordinates)
        collection.features[1].geometry.geometries.append(pico.Polygon([shell]))
        self.assertEqual(bbox.feature_collection_bbox(collection), [-180, 80, 180, 90])
        data = pico.todict(collection, write_crs=False, antimeridian_cutting=False)
        self.assertEqual(data["bbox"], [-180, 80, 180, 90])

    def test_coordinate_bbox_2d(self):
        cs = [[i, j] for i in range(0, 30, 3) for j in range(10, -10, -2)]
        bbx = bbox.coordstring_bbox(cs)
        self.assertEqual(bbx, [0, -8, 27, 10])

    def test_coordinate_bbox_3d(self):
        cs = [[i, j, k] for i in range(0, 30, 3)
                        for j in range(10, -10, -2)
                        for k in range(1, 5)]
        bbx = bbox.coordstring_bbox(cs)
        self.assertEqual(bbx, [0, -8, 1, 27, 10, 4])

    def test_coordinate_bbox_empty(self):
        cs = []
        bbx = bbox.coordstring_bbox(cs)
        self.assertTrue(bbx is None)

    def test_point_bbox_2(self):
        p = pico.Point((2, 3))
        bbx = bbox.geom_bbox(p)
        self.assertEqual(bbx, [2, 3, 2, 3])

    def test_point_bbox_3(self):
        p = pico.Point((2, 3, 1))
        bbx = bbox.geom_bbox(p)
        self.assertEqual(bbx, [2, 3, 1, 2, 3, 1])

    def test_geometrycollection_bbox_2(self):
        collection = pico.GeometryCollection(
                            [pico.Point((3, 4), None),
                             pico.Point((5, 6), None),
                             pico.LineString([(1, 2), (3, 4), (3, 2)], None)],
                            DEFAULTCRS)
        bbx = bbox.geom_bbox(collection)
        self.assertEqual(bbx, [1, 2, 5, 6])

    def test_geometrycollection_bbox_some_empty(self):
        collection = pico.GeometryCollection(
                            [pico.GeometryCollection([], None),
                             pico.Point((3, 4), None),
                             pico.Point((5, 6, 7), None)],
                            DEFAULTCRS)
        bbx = bbox.geom_bbox(collection)
        self.assertEqual(bbx, [3, 4, 7, 5, 6, 7])

    def test_geometrycollection_bbox_3(self):
        collection = pico.GeometryCollection(
                            [pico.Point((3, 4, 1), None),
                             pico.Point((5, 6, 2), None),
                             pico.LineString([(1, 2, 2), (3, 4, 5), (3, 2, 3)], None)],
                            DEFAULTCRS)
        bbx = bbox.geom_bbox(collection)
        self.assertEqual(bbx, [1, 2, 1, 5, 6, 5])

    def test_feature_bbox_2(self):
        feature = pico.Feature(
                    pico.LineString([(1,2), (1,3), (2, 2)], None),
                    {"type": "river"}, None, None)
        bbx = bbox.feature_bbox(feature)
        self.assertEqual(bbx, [1, 2, 2, 3])

    def test_feature_bbox_3(self):
        feature = pico.Feature(
                    pico.LineString([(1, 2, 1), (1, 3, 0.5), (2, 2, 0)], None),
                    {"type": "river"}, None, None)
        bbx = bbox.feature_bbox(feature)
        self.assertEqual(bbx, [1, 2, 0, 2, 3, 1])

    def test_feature_collection_bbox_empty(self):
        collection = pico.FeatureCollection([], None)
        self.assertTrue(bbox.feature_collection_bbox(collection) is None)

    def test_feature_collection_bbox(self):
        feature1 = pico.Feature(pico.LineString([(1,2), (1,3), (2, 2)], None),
                                {"type": "river"}, None, None)

        feature2 = pico.Feature(pico.Point((0,2), None),
                                {"type": "spring"}, None, None)
        collection = pico.FeatureCollection([feature1, feature2], None)
        bbx = bbox.feature_collection_bbox(collection)
        self.assertEqual(bbx, [0, 2, 2, 3])

class FixedPrecisionTests(unittest.TestCase):

    def test_scalar(self):
        self.assertEqual(fixed_precision(3.141592654, 3), 3.142)

    def test_list(self):
        self.assertEqual(fixed_precision([1.234567, 2.345678, 3.456789], 3),
                                         [1.235, 2.346, 3.457])

    def test_nested_list(self):
        self.assertEqual(fixed_precision([[1.234567, 2.345678], 3.456789], 3),
                                         [[1.235, 2.346], 3.457])


class MergeBurstTests(unittest.TestCase):

    def test_merge_empty(self):
        with self.assertRaises(ValueError):
            merge([])

    def test_merge_one(self):
        pt = pico.Point((1, 2))
        merged = merge([pt])
        self.assertEqual(pt, merged)

    def test_merge_points(self):
        pts = [pico.Point((1, 2)),
               pico.Point((3, 4)),
               pico.Point((5, 6)),
               pico.Point((7, 8))]
        merged = merge(pts)
        self.assertEqual(type(merged).__name__, "MultiPoint")
        self.assertEqual(len(merged.coordinates), 4)

    def test_merge_linestrings(self):
        lns = [pico.LineString([(1, 2), (2, 2), (1, 1), (-1, 2)]),
               pico.LineString([(3, 4), (3, 4), (3, 2), (-3, 4)]),
               pico.LineString([(5, 6), (4, 6), (5, 3), (-5, 6)]),
               pico.LineString([(7, 8), (5, 8), (7, 4), (-7, 8)])]
        merged = merge(lns)
        self.assertEqual(type(merged).__name__, "MultiLineString")
        self.assertEqual(len(merged.coordinates), 4)

    def test_merge_polygons(self):
        plg = [pico.Polygon([[(1, 2), (2, 2), (1, 1), (-1, 2), (1, 2)]]),
               pico.Polygon([[(3, 4), (3, 4), (3, 2), (-3, 4), (3, 4)]]),
               pico.Polygon([[(5, 6), (4, 6), (5, 3), (-5, 6), (5, 6)]]),
               pico.Polygon([[(7, 8), (5, 8), (7, 4), (-7, 8), (7, 8)]])]
        merged = merge(plg)
        self.assertEqual(type(merged).__name__, "MultiPolygon")
        self.assertEqual(len(merged.coordinates), 4)

    def test_merge_same_type_multipart_geometries(self):
        shell = [(0, 0), (3, 0), (3, 3), (0, 3), (0, 0)]
        hole = [(1, 1), (1, 2), (2, 2), (2, 1), (1, 1)]
        triangle = [(4, 4), (6, 4), (6, 5), (4, 4)]
        cases = [
            (pico.MultiPoint, [(1, 2), (3, 4)], [(5, 6)]),
            (pico.MultiLineString, [[(1, 2), (3, 4)]], [[(5, 6), (7, 8)], [(9, 10), (11, 12)]]),
            (pico.MultiPolygon, [[shell, hole]], [[triangle]]),
        ]
        for constructor, left_coordinates, right_coordinates in cases:
            with self.subTest(constructor=constructor):
                left = constructor(left_coordinates, crs=DEFAULTCRS)
                right = constructor(right_coordinates, crs=DEFAULTCRS)
                result = merge(iter([left, right]))

                self.assertIs(type(result), constructor)
                self.assertEqual(result.coordinates, left.coordinates + right.coordinates)
                self.assertEqual(result.crs, DEFAULTCRS)

                right.crs = None
                with self.assertRaisesRegex(ValueError, "all inputs must share the same CRS"):
                    merge([left, right])

    def test_merge_geometrycollections(self):
        gcs = [pico.GeometryCollection([
                    pico.Point((1, 2)),
                    pico.LineString([(2, 2), (1, 1), (-1, 2)])]),
               pico.GeometryCollection([
                    pico.MultiPoint([(7, 8), (5, 8), (7, 4), (-7, 8)]),
                    pico.Point((9, 8))])
               ]
        merged = merge(gcs)
        self.assertEqual(type(merged).__name__, "GeometryCollection")
        self.assertEqual(len(merged.geometries), 2)

    def test_merge_geometries(self):
        gms = [pico.LineString([(1, 2), (2, 2), (1, 1), (-1, 2)]),
               pico.Point((3, 4)),
               pico.Polygon([[(5, 6), (4, 6), (2, 5), (5, 5), (5, 6)]])]
        merged = merge(gms)
        self.assertEqual(type(merged).__name__, "GeometryCollection")
        self.assertEqual(len(merged.geometries), 3)

    def test_merge_features(self):
        gms = [pico.Feature(
                    pico.LineString([(1, 2), (2, 2), (1, 1), (-1, 2)]),
                    {"desc": "single linestring"}
                    ),
               pico.Feature(pico.Point((3, 4)),
                   {"desc": "single point"}),
               pico.Feature(pico.GeometryCollection(
                   [pico.LineString([(1, 2), (2, 3), (1, 4)]),
                    pico.Point((-2, -3))]),
                   {"desc": "collection of geometries"}),
               pico.Feature(pico.Polygon([[(5, 6), (4, 6), (2, 5), (5, 5), (5, 6)]]),
                   {"desc": "single polygon"})]
        merged = merge(gms)
        self.assertEqual(type(merged).__name__, "FeatureCollection")
        self.assertEqual(len(merged.features), 4)

    def test_merge_features_featurecollections(self):
        gms = [pico.Feature(pico.LineString([(1, 2), (2, 2), (1, 1), (-1, 2)]),
                            {"desc": "single linestring"}),
               pico.FeatureCollection(
                   [pico.Feature(pico.Point((3, 4)),
                       {"desc": "single point"}),
                    pico.Feature(pico.GeometryCollection(
                       [pico.LineString([(1, 2), (2, 3), (1, 4)]),
                        pico.Point((-2, -3))]),
                       {"desc": "collection of geometries"})]
               ),
               pico.Feature(pico.Polygon([[(5, 6), (4, 6), (2, 5), (5, 5), (5, 6)]]),
                            {"desc": "single polygon"})]
        merged = merge(gms)
        self.assertEqual(type(merged).__name__, "FeatureCollection")
        self.assertEqual(len(merged.features), 4)

    def test_merge_features_retains_inherited_crs(self):
        projected = {"type": "name", "properties": {"name": "EPSG:3857"}}
        line = pico.LineString([(-100, 10), (100, 20)])
        inherited = pico.Feature(line, {"name": "original"}, id=1)
        tagged = pico.Feature(pico.Point((1, 2)), {}, crs=DEFAULTCRS)
        standalone = pico.Feature(pico.Point((3, 4)), {})
        collection = pico.FeatureCollection([inherited, tagged], crs=projected)

        merged = merge([collection, standalone])
        copied, unchanged, final = merged.features
        self.assertIsNone(inherited.crs)
        self.assertIsNot(copied, inherited)
        self.assertIs(copied.geometry, line)
        self.assertEqual(copied.crs, projected)
        self.assertEqual(copied.id, inherited.id)
        self.assertEqual(copied.properties, inherited.properties)
        self.assertIs(unchanged, tagged)
        self.assertIs(final, standalone)
        read = pico.fromstring(pico.tostring(merged, write_crs=True)).raw
        self.assertEqual(read.features[0].geometry.crs, projected)
        self.assertEqual(pico.todict(read)["features"][0]["geometry"]["type"], "LineString")

    def test_merge_featurecollections(self):
        fcs = [pico.FeatureCollection([
                   pico.Feature(
                        pico.LineString([(1, 2), (2, 2), (1, 1), (-1, 2)]),
                        {"desc": "single linestring"}),
                   pico.Feature(
                        pico.LineString([(0, 2), (1, -1), (1, 0), (-1, 3)]),
                        {"desc": "another linestring"})]),
               pico.FeatureCollection(
                   [pico.Feature(pico.Point((3, 4)),
                       {"desc": "single point"}),
                    pico.Feature(pico.GeometryCollection(
                       [pico.LineString([(1, 2), (2, 3), (1, 4)]),
                        pico.Point((-2, -3))]),
                       {"desc": "collection of geometries"})])]
        merged = merge(fcs)
        self.assertEqual(type(merged).__name__, "FeatureCollection")
        self.assertEqual(len(merged.features), 4)

    def test_burst_multipoint(self):
        result = list(burst(pico.MultiPoint([(1, 2), (3, 4), (5, 6)])))
        self.assertEqual(len(result), 3)
        self.assertEqual(type(result[0]).__name__, "Point")
        self.assertEqual(type(result[1]).__name__, "Point")
        self.assertEqual(type(result[2]).__name__, "Point")

    def test_burst_point(self):
        result = list(burst(pico.Point((1, 2))))
        self.assertEqual(len(result), 1)
        self.assertEqual(type(result[0]).__name__, "Point")

    def test_burst_geometrycollection(self):
        result = list(burst(pico.GeometryCollection([
            pico.Point((1, 2)),
            pico.LineString([(3, 4), (5, 6), (7, 6)]),
            pico.Polygon([[(1, 1), (2, 2), (2, 3), (1, 2), (1, 1)]]),
            pico.MultiLineString([[(0, 0), (0, 1), (1, 1)],
                                  [(0, 0), (1, 0), (1, 1)]])
            ], crs=DEFAULTCRS)))
        self.assertEqual(len(result), 5)
        self.assertEqual(result[0].crs, DEFAULTCRS)

    def test_burst_keeps_member_crs_in_untagged_collection(self):
        point = pico.Point((1, 2), crs=DEFAULTCRS)
        (result,) = burst(pico.GeometryCollection([point]))
        self.assertIs(result, point)
        self.assertEqual(point.crs, DEFAULTCRS)

    def test_burst_uses_nearest_crs_without_mutating_shared_members(self):
        projected = {"type": "name", "properties": {"name": "EPSG:3857"}}
        point = pico.Point((1, 2))
        tagged = pico.Point((3, 4), crs=DEFAULTCRS)
        nested = pico.GeometryCollection([point, tagged, pico.MultiPoint([(5, 6)])], crs=projected)
        collection = pico.GeometryCollection([point, nested], crs=DEFAULTCRS)

        outer, inner, explicit, split = burst(collection)
        self.assertEqual(outer.crs, DEFAULTCRS)
        self.assertEqual(inner.crs, projected)
        self.assertEqual(explicit.crs, DEFAULTCRS)
        self.assertEqual(split.crs, projected)
        self.assertIsNot(outer, point)
        self.assertIsNot(inner, point)
        self.assertIs(explicit, tagged)
        self.assertIsNone(point.crs)

    def test_burst_multipolygon(self):
        result = list(burst(pico.MultiPolygon([
                                    [[(1, 2), (2, 3), (1, 3), (1, 2)]],
                                    [[(1, 2), (-2, -3), (-1, -3), (1, 2)]]],
                                    crs=DEFAULTCRS)))
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0].crs, DEFAULTCRS)

    def test_burst_feature_collection(self):
        projected = {"type": "name", "properties": {"name": "EPSG:3857"}}
        feature = pico.Feature(pico.Point((1, 2)), properties={"desc": "a point"}, id=1)
        tagged = pico.Feature(pico.MultiPolygon([
            [[(1, 2), (2, 3), (1, 3), (1, 2)]],
            [[(1, 2), (-2, -3), (-1, -3), (1, 2)]],
        ]), properties={"desc": "some triangles"}, crs=projected)

        inherited, explicit = burst(pico.FeatureCollection([feature, tagged], crs=DEFAULTCRS))
        self.assertEqual(inherited, pico.Feature(feature.geometry, feature.properties, 1, DEFAULTCRS))
        self.assertIs(inherited.geometry, feature.geometry)
        self.assertIsNot(inherited, feature)
        self.assertIsNone(feature.crs)
        self.assertIs(explicit, tagged)
        self.assertEqual(tagged.crs, projected)

if __name__ == "__main__":
    unittest.main()
