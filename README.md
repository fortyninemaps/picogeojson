# picogeojson

[![Build Status](https://travis-ci.org/fortyninemaps/picogeojson.svg?branch=master)](https://travis-ci.org/fortyninemaps/picogeojson)
[![Coverage Status](https://coveralls.io/repos/github/fortyninemaps/picogeojson/badge.svg?branch=master)](https://coveralls.io/github/fortyninemaps/picogeojson?branch=master)

# picogeojson

*picogeojson* is a Python library for reading, writing, and working with
GeoJSON. It emphasizes standard compliance ([RFC
7946](https://tools.ietf.org/html/rfc7946)) and ergonomics.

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
geometries. Geographic polygons can touch both poles, spiral through several
turns, and have holes that cross the antimeridian. Cutting follows the shorter
longitude step along each edge and keeps the literal direction of an exact
180° step. An intermediate vertex can specify a longer route. An explicit
rectangle spanning both seam sides represents the full band between its parallels.
[Polygon clipping design](docs/polygon-clipping.md)

**`write_bbox`**: *bool*: Write an optional `bbox` member to the GeoJSON object.

**`write_crs`**: *bool | None*. Whether to force or prevent the writing of
legacy CRS declarations. By default, CRS declarations are only written on
geometetries with an explicit CRS that isn't known to be compatible with
`urn:ogc:def:crs:OGC::CRS84`.

**`precision`**: *int*: Restrict the number of decimal digits in the written
coordinates (5 results in precision of 1 meter or better for longitude-latitude
coordinates). Polygon parts and holes whose rings have zero area after rounding
are dropped. If all parts collapse, the result is an empty GeometryCollection
without a `bbox`.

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

The benchmark reads a 6.28 MB GeoJSON file containing 1,261 Australian coastline
features and saves it to a fresh temporary file. Times are medians of 12 serial
runs after warm-up on CPython 3.12.3 with an Intel Core i7-8550U.

| Library | Open and parse (ms) | Save (ms) |
|---------|--------------------:|----------:|
| `picogeojson` `a1bf15f` (`orjson` 3.13.0) | 151 | 228 |
| `geojson` 3.3.0 | 569 | 441 |
| Python standard `json` | 131 | 516 |

Each library used its default settings. All four outputs contained 1,261
features.
