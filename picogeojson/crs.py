from collections.abc import Mapping

from ._typing import CRS


DEFAULTCRS: dict[str, str | dict[str, str]] = {
    "type": "name",
    "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"},
}

_CRS84_NAMES = {
    "crs:84",
    "crs84",
    "http://www.opengis.net/def/crs/ogc/0/crs84",
    "http://www.opengis.net/def/crs/ogc/1.3/crs84",
    "https://www.opengis.net/def/crs/ogc/0/crs84",
    "https://www.opengis.net/def/crs/ogc/1.3/crs84",
    "ogc:crs84",
    "urn:ogc:def:crs:ogc::crs84",
    "urn:ogc:def:crs:ogc:1.3:crs84",
}


def _supports_antimeridian_cutting(crs: CRS | None) -> bool:
    if crs is None:
        return True
    properties = (crs.get("properties") if isinstance(crs, Mapping) and crs.get("type") == "name"
                  else None)
    name = properties.get("name") if isinstance(properties, Mapping) else None
    return isinstance(name, str) and name.casefold() in _CRS84_NAMES


def _require_antimeridian_cutting_crs(crs: CRS | None) -> None:
    if not _supports_antimeridian_cutting(crs):
        raise ValueError(f"antimeridian cutting requires CRS84, got {crs!r}")
