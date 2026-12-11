# picogeojson

[![Build Status](https://travis-ci.org/fortyninemaps/picogeojson.svg?branch=master)](https://travis-ci.org/fortyninemaps/picogeojson)
[![Coverage Status](https://coveralls.io/repos/github/fortyninemaps/picogeojson/badge.svg?branch=master)](https://coveralls.io/github/fortyninemaps/picogeojson?branch=master)

# picogeojson

*picogeojson* is a Python library for reading, writing, and working with
GeoJSON. It emphasizes standard compliance ([RFC
7946](https://tools.ietf.org/html/rfc7946)) and ergonomics. *picogeojson*
implements antimeridian cutting and support for polar bounding boxes.

Requires CPython 3.10 or later and uses [orjson](https://pypi.org/project/orjson/)
to encode and decode GeoJSON.

## Encoding and Decoding

GeoJSON files or strings are read using `fromstring()`, `fromfile()`,  or
`fromdict()`.

```python
picogeojson.fromstring('{"type": "Point", "coordinates": [1.0, 3.0]}')
# -> <picogeojson.map.Map object at ...>
```

GeoJSON objects are serialized with `tostring()`, `tofile()`, or `todict()`.

```python
picogeojson.tostring(
    picogeojson.Point([1.0, 3.0])
)
# -> {"coordinates": [1.0, 3.0], "type": "Point"}'
```

JSON files are read and written as UTF-8. Integers outside orjson's 64-bit
range may lose precision when read, and serializing them raises `TypeError`.

All of the serialization functions accept the following options:

**`antimeridian_cutting`**: *bool | None*. The default (`None`) cuts geometries
at the 180th meridian if they use a supported CRS (e.g. CRS84). `True` also
raises `ValueError` for unsupported CRSs. `False` disables cutting for all
geometries. See [Longitude paths and polar regions](#longitude-paths-and-polar-regions)
for how the writer interprets long edges.

**`write_bbox`** (*bool*, default `True`) writes a bounding box when the
object has coordinates. Set it to `False` to omit all bounding boxes.
See [Reading and writing bounds](#reading-and-writing-bounds).

**`write_crs`**: *bool | None*. Whether to force or prevent the writing of
legacy CRS declarations. By default, CRS declarations are only written on
geometetries with an explicit CRS that isn't known to be compatible with
`urn:ogc:def:crs:OGC::CRS84`.

**`precision`**: *int*: Restrict the number of decimal digits in the written
coordinates (5 results in precision of 1 meter or better for longitude-latitude
coordinates). The writer restores ring orientation after rounding and drops
collapsed holes and polygon parts, including parts wholly consumed by holes.
If all parts collapse, the result is an empty GeometryCollection without a
`bbox`.

### Longitude paths and polar regions

When cutting geographic coordinates across the antimeridian, picogeojson takes
the **shorter longitude path** between consecutive positions. A difference
greater than 180° crosses the date line. At exactly 180° the edge follows the
direction given by the coordinates. Edges are straight in longitude and
latitude, with linear interpolation of height where both endpoints supply one.

For example, these two lines have the same endpoints and take different routes.

```python
across_date_line = picogeojson.LineString([(170, 10), (-170, 10)])
through_greenwich = picogeojson.LineString([(170, 10), (0, 10), (-170, 10)])

picogeojson.todict(across_date_line)["type"]   # "MultiLineString"
picogeojson.todict(through_greenwich)["type"]  # "LineString"
```

Use intermediate vertices on **each** long edge of a wide polygon to specify its
route. Alternatively, `antimeridian_cutting=False` keeps the supplied edges for
that write. A subsequent reader may still interpret a long edge differently.
This convention is how picogeojson infers a crossing when applying [RFC 7946
§3.1.9](https://www.rfc-editor.org/rfc/rfc7946.html#section-3.1.9).

For a ring making one complete turn in longitude, the filled region lies on
the left. An eastward exterior encloses the North Pole and a westward exterior
encloses the South Pole. **Reversing such a ring selects the complementary
region.** A hole winding in the opposite direction removes the pole. Cutting
adds the necessary seam and pole vertices so the coordinates identify the
region even with `write_bbox=False`. A strip can make several turns on its
outward and return paths as long as the net winding is zero.

The longitudes −180° and +180° represent the same meridian. A direct step
between them contributes **zero** longitude change. In the first ring below,
only the northern edge goes through Greenwich. It travels westward, so the
polygon encloses the South Pole. Adding a vertex at Greenwich on the southern
edge makes a band from 0° to 10° north instead.

```python
cap = [(-180, 0), (180, 0), (180, 10), (0, 10), (-180, 10), (-180, 0)]
band = [(-180, 0), (0, 0), (180, 0), (180, 10), (0, 10), (-180, 10), (-180, 0)]

picogeojson.todict(picogeojson.Polygon([cap]))["bbox"]   # [-180, -90, 180, 10]
picogeojson.todict(picogeojson.Polygon([band]))["bbox"]  # [-180, 0, 180, 10]
```

Omitting both intermediate vertices leaves a ring that retraces the same
meridian and bounds no surface. Cutting that degenerate ring raises `ValueError`.

Geographic bounds account for enclosed poles even when cutting is disabled.
Separate features near the date line can have a western longitude greater
than the eastern longitude, as in [RFC 7946 §5.2](https://www.rfc-editor.org/rfc/rfc7946.html#section-5.2).
Bounds retain the full longitude interval when both seam edges are explicit.

The writer may insert a collinear vertex if converting to floating point or
rounding would send an edge around the other side of the globe. If the
requested decimal grid has no such vertex, the writer raises `ValueError`.
Use more digits or add intermediate positions before serialization.

### Reading and writing bounds

The reader retains valid `bbox` members on geometries, features and
collections, including nested objects. A supplied box can include a margin
around the coordinates or span the antimeridian.

```python
source = {
    "type": "MultiPoint",
    "coordinates": [[177, -20], [-178, -16]],
    "bbox": [176, -21, -177, -15],
}
islands = picogeojson.fromdict(source).raw
picogeojson.todict(islands)["bbox"]  # [176, -21, -177, -15]
```

The writer reuses the supplied box while the axis limits stay the same
and the box still covers every connected part of the output. If editing,
rounding or cutting changes those limits, the writer computes fresh bounds.
Malformed boxes and boxes that exclude part of the geometry are ignored.
Objects without coordinates get no box.

Foreign members such as a top-level `title` are ignored on input. To retain
application data on a Feature, put it in `properties`.

### Reading and transforming data

When reading GeoJSON, *picogeojson* returns a *Map* object, which is a container
for GeoJSON. Useful methods on *Map* objects include:

**`Map.extract(geotype)`**: creates a generator for geometries of type
*geotype*, as in

```python
geojson = picogeojson.loads(...)

for linestring in geojson.extract(picogeojson.LineString):
    print(linestring)
```

**`Map.extract_features(geotype=None, properties=None)`**: similar to
`Map.extract`, this extract GeoJSON features, optionally filtering by
properties.

```python
geojson = picogeojson.loads(...)

for lake in geojson.features("Polygon", {"type": "Lake", "state": "Oregon"}):
    lakes_in_oregon.append(lake)
```

**`Map.map(function, geotype)`**: returns a new `Map` with *function* applied to
every contained GeoJSON geometry of type *geotype*.

**`Map.map_features(function, geotype)`**: returns a new `Map` with *function*
applied to every contained GeoJSON feature containing geometry *geotype* and
matching *properties*.

## Types and transformations

In order to create or work with GeoJSON, *picogeojson* defines constructors for
all GeoJSON types:

```python
pt = picogeojson.Point([1.0, 3.5])

polygon = picogeojson.Polygon([[[100.0, 20.0], [102.0, 19.7], [102.3, 23.0],
                                [100.1, 22.8], [100.0, 20.0]]])

feature = picojson.Feature(polygon, {"id": "example polygon"})
```

When constructing geometries, *picogeojson* takes care of ensuring that
coordinate rings are closed and oriented correctly and that coordinates are
nested to the correct depth.

The following methods are available:

| Type               | `.transform` | `.map` | `.flatmap` |
|--------------------|--------------|--------|------------|
| Point              | x            | -      | -          |
| LineString         | x            | -      | -          |
| Polygon            | x            | -      | -          |
| MultiPoint         | x            | -      | -          |
| MultiLineString    | x            | -      | -          |
| MultiPolygon       | x            | -      | -          |
| GeometryCollection | x            | x      | x          |
| Feature            | x            | x      | -          |
| FeatureCollection  | x            | x      | x          |

**`.transform`** operates on coordinates, returning a new geometry or feature
with a function applied to each coordinate pair.

**`.map`** applies a function to each member of a *GeometryCollection* or
*FeatureCollection*. *Feature*s have a `.map_geometry` and a `.map_properties`
that apply functions to the underlying geometry or properties dict,
respectively.

**`.flatmap`** applies a function to each member of a collection, constructing a
new collection by concatenating the result of each application.

## Miscellaneous

GeoJSON objects may be composed (`merge()`) or split (`burst()`).

```python
points = [picogeojson.Point((1, 2)),
          picogeojson.Point((3, 4)),
          picogeojson.Point((5, 6))]

merged_points = picogeojson.merge(points)
# -> MultiPoint(coordinates=[(1, 2), (3, 4), (5, 6)])

split_points = picogeojson.burst(merged_points)
# -> [Point((1, 2)), Point((3, 4)), Point((5, 6))]
```

## Performance

Run the file benchmarks from the root of a source checkout in a virtual
environment. The benchmark requirements pin the versions used below.

```sh
python -m pip install -r benchmarks/requirements.txt
python -m benchmarks
```

To measure just one workload or save individual timings for comparison
between revisions, use the same command with options.

```sh
python -m benchmarks australia
python -m benchmarks polar --library picogeojson --runs 5
python -m benchmarks polar --library picogeojson-simple --runs 5
python -m benchmarks antimeridian --json > antimeridian.json
```

| Workload | Input | What the picogeojson writer does |
|----------|-------|----------------------------------|
| `australia` | 1,261 Australian coastline features, 146,501 positions | Writes ordinary MultiPolygons without splitting them |
| `polar` | North and south caps and a band, 4,100 positions | Closes both caps along the poles and cuts a ring with a pole-winding hole into a band |
| `antimeridian` | Two polygons with seven holes, 2,124 positions | Cuts three crossing holes into the exterior, preserves four interior holes and assembles 35 polygon parts |

The [fixtures](benchmarks/fixtures.py) decompress and verify a bundled copy of
the original 6,275,489-byte `australia/australia.geojson` coastline export and
generate both synthetic files before timing.
Each round opens and parses the same original input and saves the parsed
object to a fresh temporary file. The default picogeojson writer therefore
cuts the synthetic geometries on every run. Timings include opening and
closing files. They exclude fixture setup, explicit garbage collection and
output checks.

The runner checks each warm-up output, rotates the order of configurations
between rounds and verifies that each produces identical bytes on every repetition.
`--json` includes environment details, input and output SHA-256 hashes, medians
and individual samples. Compare runs on the same machine with matching input
hashes and dependency versions.

### Reference timings

Median wall times in milliseconds over 12 measured rounds after one warm-up
per configuration. The run used the library at `a16f5aa`, CPython 3.12.3 and
orjson 3.13.0 on an Intel Core i7-8550U, pinned to one CPU with
`taskset -c 2 python -m benchmarks --json`.

**picogeojson** and **geojson** use the library defaults for reading and
writing. However, `picogeojson` performs antimeridian cutting and polar bounds
calculations that strongly affect the timings that emphasise polar and
dateline-spanning geometries. **picogeojson simple** sets
`antimeridian_cutting=False` and `write_bbox=False`, which bring the behaviour
closer in line with `geojson`'s defaults.

| Workload | Operation | picogeojson | picogeojson simple| geojson 3.3.0 |
|----------|-----------|--------------------:|------------------:|--------------:|
| Australia | Read | 162.45 | 166.66 | 553.86 |
| Australia | Write | 184.62 | 118.10 | 455.13 |
| Polar | Read | 4.23 | 4.21 | 14.91 |
| Polar | Write | 148.53 | 2.75 | 13.95 |
| Antimeridian | Read | 1.86 | 1.87 | 7.98 |
| Antimeridian | Write | 256.61 | 1.47 | 7.18 |
