"""Build uncut input files independently of the library being measured."""

import json
import lzma
from hashlib import sha256
from itertools import pairwise
from math import cos, sin, tau
from pathlib import Path
from typing import Any


Ring = list[tuple[float, float]]
AUSTRALIA_SHA256 = "38b7fc512fffb228ec4ed0f3770ac97d9ac2c1e0e815306e095ec004bb4d795c"


def australia() -> bytes:
    data = lzma.decompress(Path(__file__).with_name("australia.geojson.xz").read_bytes())
    if sha256(data).hexdigest() != AUSTRALIA_SHA256:
        raise ValueError("Australia benchmark input does not match the reference file")
    return data


def collection(polygons: dict[str, list[Ring]]) -> bytes:
    features = []
    for name, rings in polygons.items():
        # Close each ring without changing its direction or cutting any edges.
        geometry = {"type": "Polygon", "coordinates": [ring + ring[:1] for ring in rings]}
        features.append({"type": "Feature", "properties": {"name": name}, "geometry": geometry})
    return json.dumps({"type": "FeatureCollection", "features": features},
                      separators=(",", ":"), allow_nan=False).encode()


def shore(latitude: float) -> Ring:
    # Offset the grid so closing the ring crosses the date line between vertices.
    count = 1024
    ring = []
    for i in range(count):
        t = tau * i / count
        y = latitude + 3 * sin(7 * t) + cos(31 * t) + .2 * sin(109 * t)
        ring.append((-180 + (i + .25) * 360 / count, round(y, 6)))
    return ring


def polar() -> bytes:
    return collection({
        "north cap": [shore(80)],
        "south cap": [shore(-80)[::-1]],
        "band": [shore(45), shore(62)[::-1]],
    })


def ellipse(x: float, y: float, rx: float, ry: float, count: int) -> Ring:
    return [(round(x + rx * cos(t), 6), round(y + ry * sin(t), 6))
            for t in (tau * i / count for i in range(count))]


def wrap(ring: Ring) -> Ring:
    return [(x - 360 if x > 180 else x, y) for x, y in ring]


def antimeridian() -> bytes:
    # Construct in a continuous longitude interval first. Three holes straddle
    # the date line and one on each side remains entirely inside its part.
    shell = ellipse(180.25, 30, 18, 24, 1024)
    holes = [ellipse(180.5, 30, 6, 7, 256),
             ellipse(180.5, 16, 4, 4, 128), ellipse(180.5, 44, 4, 4, 128),
             ellipse(169, 30, 2, 4, 128), ellipse(191, 30, 2, 4, 128)]

    # Each of the 32 teeth produces a separate part across the date line.
    teeth = [(187.25 if i % 2 else 174.5, -58 + .75 * i) for i in range(65)]
    comb = [(161, -58), *teeth, (161, -10)]
    return collection({
        "perforated ellipse": [wrap(shell), *(wrap(hole[::-1]) for hole in holes)],
        "comb": [wrap(comb), ellipse(167, -46, 4, 5, 128)[::-1],
                 ellipse(167, -22, 4, 5, 128)[::-1]],
    })


WORKLOADS = {"australia": australia, "polar": polar, "antimeridian": antimeridian}


def check_output(workload: str, data: dict[str, Any], *, clipped: bool) -> None:
    """Check the warm-up output before collecting timings."""
    features = data["features"]
    expected = {"australia": 1261, "polar": 3, "antimeridian": 2}
    if data["type"] != "FeatureCollection" or len(features) != expected[workload]:
        raise ValueError(f"Invalid feature collection for {workload}")
    if not clipped and "bbox" in data:
        raise ValueError(f"Unexpected bounding box in {workload}")
    if workload == "australia":
        return
    if not clipped:
        # Both synthetic inputs start with uncut polygons. The polar band
        # keeps its hole, and the date-line polygons keep all seven holes.
        ring_counts = [1, 1, 2] if workload == "polar" else [6, 3]
        for feature, count in zip(features, ring_counts, strict=True):
            geometry = feature["geometry"]
            if geometry["type"] != "Polygon" or len(geometry["coordinates"]) != count:
                raise ValueError(f"Expected uncut polygons in {workload}")
        return

    # Count the surviving holes. A crossing hole becomes part of the exterior.
    shapes = []
    for feature in features:
        geometry = feature["geometry"]
        coords = geometry["coordinates"]
        parts = [coords] if geometry["type"] == "Polygon" else coords
        shapes.append((len(parts), sum(len(part) - 1 for part in parts)))
        for part in parts:
            for ring in part:
                if (len(ring) < 4 or ring[0] != ring[-1]
                        or any(abs(a[0] - b[0]) > 180 for a, b in pairwise(ring))):
                    raise ValueError(f"Invalid clipped ring in {workload}")
    if workload == "polar":
        if shapes != [(1, 0)] * 3 or data["bbox"] != [-180, -90, 180, 90]:
            raise ValueError("Expected both polar caps and a band")
    elif shapes != [(2, 2), (33, 2)]:
        raise ValueError(f"Unexpected antimeridian parts and holes: {shapes}")
