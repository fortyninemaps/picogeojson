from itertools import chain, zip_longest

def _coordinate_bbox(geometry_type, coordinates):
    if geometry_type == "Point":
        positions = (coordinates,)
    elif geometry_type in ("LineString", "MultiPoint"):
        positions = coordinates
    elif geometry_type in ("Polygon", "MultiLineString"):
        positions = chain.from_iterable(coordinates)
    elif geometry_type == "MultiPolygon":
        positions = chain.from_iterable(chain.from_iterable(coordinates))
    else:
        raise TypeError("type '{}' is not a geometry with a bbox".format(geometry_type))
    return coordstring_bbox(positions)

def geom_bbox(geom):
    geometry_type = type(geom).__name__
    if geometry_type == "GeometryCollection":
        return geometry_collection_bbox(geom)
    if not hasattr(geom, "coordinates"):
        raise TypeError("type '{}' is not a geometry with a bbox".format(geometry_type))
    return _coordinate_bbox(geometry_type, geom.coordinates)

def feature_bbox(feature):
    return geom_bbox(feature.geometry)

def geometry_collection_bbox(coll):
    return _combine_bboxes(map(geom_bbox, coll.geometries))

def feature_collection_bbox(coll):
    return _combine_bboxes(map(feature_bbox, coll.features))

def geojson_bbox(data):
    """ Return the bounds of the coordinates in a serialised GeoJSON object. """
    geometry_type = data["type"]
    if geometry_type == "Feature":
        return geojson_bbox(data["geometry"])
    if geometry_type == "FeatureCollection":
        return _combine_bboxes(map(geojson_bbox, data["features"]))
    if geometry_type == "GeometryCollection":
        return _combine_bboxes(map(geojson_bbox, data["geometries"]))
    return _coordinate_bbox(geometry_type, data["coordinates"])

def _combine_bboxes(boxes):
    def corners():
        for box in boxes:
            if box is not None:
                ndim = len(box) // 2
                yield box[:ndim]
                yield box[ndim:]
    return coordstring_bbox(corners())

def coordstring_bbox(coordinates):
    """ Return lower bounds followed by upper bounds, in coordinate axis order.
    Positions without an optional ordinate contribute only to their own axes.
    """
    lower = []
    upper = []
    missing = object()
    for axis in zip_longest(*coordinates, fillvalue=missing):
        if missing in axis:
            axis = [value for value in axis if value is not missing]
        lower.append(min(axis))
        upper.append(max(axis))
    return lower + upper if lower else None

