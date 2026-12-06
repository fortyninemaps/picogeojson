__version__ = "0.9.0"

from .types import (Point as Point, LineString as LineString, Polygon as Polygon,
                    MultiPoint as MultiPoint, MultiLineString as MultiLineString,
                    MultiPolygon as MultiPolygon, GeometryCollection as GeometryCollection,
                    Feature as Feature, FeatureCollection as FeatureCollection)

from .geojson import GeoJSON as GeoJSON

from .deserializer import (Deserializer as Deserializer, fromfile as fromfile,
                           fromstring as fromstring, fromdict as fromdict)

from .serializer import (Serializer as Serializer, tofile as tofile,
                         tostring as tostring, todict as todict)

from .crs import DEFAULTCRS as DEFAULTCRS

from . import antimeridian as antimeridian
from . import orientation as orientation
from . import transformations as transformations

