"""Conversion functions for converting data formats to GPX.

This module provides functions for converting from GeoJSON-like objects, WKB,
and WKT data formats to GPX objects.
"""

from __future__ import annotations

import struct
import xml.etree.ElementTree as ET
from decimal import Decimal
from typing import Any

from .gpx import GPX
from .route import Route
from .track import Track
from .track_segment import TrackSegment
from .types import Latitude, Longitude, SupportsGeoInterface
from .utils import extract_namespaces_from_string
from .validation import InvalidGPXError, validate_text
from .waypoint import Waypoint

#: WKB geometry type codes
WKB_POINT = 1
WKB_LINESTRING = 2
WKB_POLYGON = 3
WKB_MULTIPOINT = 4
WKB_MULTILINESTRING = 5
WKB_MULTIPOLYGON = 6
WKB_GEOMETRYCOLLECTION = 7

#: Z dimension flag (add to base type for 3D)
WKB_Z_FLAG = 1000
#: M dimension flag (add to base type for measured geometries)
WKB_M_FLAG = 2000
#: ZM dimension flag (add to base type for measured 3D geometries)
WKB_ZM_FLAG = 3000
#: EWKB Z flag (high bit)
EWKB_Z_FLAG = 0x80000000
#: EWKB M flag
EWKB_M_FLAG = 0x40000000
#: EWKB SRID flag (a 4-byte SRID follows the geometry type)
EWKB_SRID_FLAG = 0x20000000

#: WKT geometry type names mapped to their GeoJSON equivalents
_WKT_TYPE_MAP = {
    "POINT": "Point",
    "LINESTRING": "LineString",
    "POLYGON": "Polygon",
    "MULTIPOINT": "MultiPoint",
    "MULTILINESTRING": "MultiLineString",
    "MULTIPOLYGON": "MultiPolygon",
    "GEOMETRYCOLLECTION": "GeometryCollection",
}


def from_string(gpx_str: str | bytes, *, strict: bool = False) -> GPX:
    """Create a GPX instance from a string.

    Args:
        gpx_str: The string containing the GPX data. May also be the encoded
            GPX data as bytes, which are decoded according to the XML
            declaration (UTF-8 by default).
        strict: If True, validate the GPX against the GPX 1.1 schema before
            parsing and raise :class:`~gpx.validation.InvalidGPXError` if any
            errors are found. Defaults to False (lenient parsing).

    Returns:
        The GPX instance with namespace prefixes preserved.

    Raises:
        InvalidGPXError: If ``strict`` is True and the GPX data has schema errors.

    Example:
        >>> from gpx import from_string
        >>> gpx = from_string('''<?xml version="1.0"?>
        ... <gpx version="1.1" creator="MyApp">
        ...     <metadata><name>My Track</name></metadata>
        ... </gpx>''')
        >>> print(gpx.creator)
        MyApp

    """
    if strict:
        result = validate_text(gpx_str)
        if not result.is_valid:
            raise InvalidGPXError(result)

    # Extract namespace prefixes before parsing (ElementTree loses this info)
    namespaces = extract_namespaces_from_string(gpx_str)

    element = ET.fromstring(gpx_str)

    gpx = GPX.from_xml(element)

    # Preserve the extracted namespace prefixes
    gpx.nsmap = namespaces

    return gpx


def from_geo_interface(
    geo: dict[str, Any] | SupportsGeoInterface, *, creator: str | None = None
) -> GPX:
    """Convert a GeoJSON-like object (with __geo_interface__ property) to GPX.

    This function supports Python objects that implement the __geo_interface__
    protocol (e.g., Shapely geometries) as well as raw GeoJSON dictionaries.

    Args:
        geo: A dictionary with GeoJSON structure or an object with __geo_interface__ property.
        creator: The creator string for the GPX. Defaults to None (uses default).

    Returns:
        A GPX object.

    Raises:
        ValueError: If the geometry type is not supported.

    Example:
        >>> from shapely.geometry import Point
        >>> from gpx import from_geo_interface
        >>> point = Point(4.0, 52.0)
        >>> gpx = from_geo_interface(point)

    """
    # Support objects with __geo_interface__ property
    if isinstance(geo, SupportsGeoInterface):
        geo = geo.__geo_interface__

    gpx_kwargs: dict[str, Any] = {}
    if creator:
        gpx_kwargs["creator"] = creator

    geo_type = geo.get("type")

    if geo_type == "FeatureCollection":
        return _feature_collection_to_gpx(geo, gpx_kwargs)
    if geo_type == "Feature":
        return _feature_to_gpx(geo, gpx_kwargs)
    if geo_type in ("Point", "LineString", "MultiLineString", "MultiPoint"):
        return _geometry_to_gpx(geo, gpx_kwargs)
    if geo_type == "GeometryCollection":
        return _geometry_collection_to_gpx(geo, gpx_kwargs)

    msg = f"Unsupported GeoJSON type: {geo_type}"
    raise ValueError(msg)


def from_wkb(wkb: bytes, *, creator: str | None = None) -> GPX:
    """Convert Well-Known Binary (WKB) to GPX.

    Supports both standard WKB and EWKB (Extended WKB) with Z coordinates.

    Args:
        wkb: WKB as bytes.
        creator: The creator string for the GPX. Defaults to None (uses default).

    Returns:
        A GPX object.

    Raises:
        ValueError: If the WKB format is invalid or geometry type is unsupported.

    Example:
        >>> from gpx import from_wkb
        >>> # WKB for POINT(4.0 52.0)
        >>> wkb = bytes.fromhex("0101000000000000000000104000000000004a4a40")
        >>> gpx = from_wkb(wkb)

    """
    gpx_kwargs: dict[str, Any] = {}
    if creator:
        gpx_kwargs["creator"] = creator

    try:
        geometry, offset = _parse_wkb_geometry(wkb, 0)
    except struct.error as e:
        # Raised when the data ends before a declared count or coordinate
        msg = "Invalid WKB: unexpected end of data"
        raise ValueError(msg) from e
    if offset != len(wkb):
        msg = "Invalid WKB: trailing data after geometry"
        raise ValueError(msg)
    return _wkb_geometry_to_gpx(geometry, gpx_kwargs)


def from_wkt(wkt: str, *, creator: str | None = None) -> GPX:
    """Convert Well-Known Text (WKT) to GPX.

    Args:
        wkt: WKT string.
        creator: The creator string for the GPX. Defaults to None (uses default).

    Returns:
        A GPX object.

    Raises:
        ValueError: If the WKT format is invalid or geometry type is unsupported.

    Example:
        >>> from gpx import from_wkt
        >>> gpx = from_wkt("POINT (4.0 52.0)")

    """
    gpx_kwargs: dict[str, Any] = {}
    if creator:
        gpx_kwargs["creator"] = creator

    geometry = _parse_wkt(wkt)
    return _wkt_geometry_to_gpx(geometry, gpx_kwargs)


def _feature_collection_to_gpx(fc: dict[str, Any], gpx_kwargs: dict[str, Any]) -> GPX:
    """Convert a GeoJSON FeatureCollection to GPX."""
    waypoints: list[Waypoint] = []
    routes: list[Route] = []
    tracks: list[Track] = []

    for feature in fc.get("features", []):
        _process_geojson_feature(feature, waypoints, routes, tracks)

    return GPX(wpt=waypoints, rte=routes, trk=tracks, **gpx_kwargs)


def _feature_to_gpx(feature: dict[str, Any], gpx_kwargs: dict[str, Any]) -> GPX:
    """Convert a GeoJSON Feature to GPX."""
    waypoints: list[Waypoint] = []
    routes: list[Route] = []
    tracks: list[Track] = []

    _process_geojson_feature(feature, waypoints, routes, tracks)

    return GPX(wpt=waypoints, rte=routes, trk=tracks, **gpx_kwargs)


def _geometry_to_gpx(geometry: dict[str, Any], gpx_kwargs: dict[str, Any]) -> GPX:
    """Convert a GeoJSON geometry to GPX."""
    waypoints: list[Waypoint] = []
    routes: list[Route] = []
    tracks: list[Track] = []

    _process_geojson_geometry(geometry, None, waypoints, routes, tracks)

    return GPX(wpt=waypoints, rte=routes, trk=tracks, **gpx_kwargs)


def _geometry_collection_to_gpx(gc: dict[str, Any], gpx_kwargs: dict[str, Any]) -> GPX:
    """Convert a GeoJSON GeometryCollection to GPX."""
    waypoints: list[Waypoint] = []
    routes: list[Route] = []
    tracks: list[Track] = []

    for geometry in gc.get("geometries", []):
        _process_geojson_geometry(geometry, None, waypoints, routes, tracks)

    return GPX(wpt=waypoints, rte=routes, trk=tracks, **gpx_kwargs)


def _process_geojson_feature(
    feature: dict[str, Any],
    waypoints: list[Waypoint],
    routes: list[Route],
    tracks: list[Track],
) -> None:
    """Process a GeoJSON Feature and add to appropriate list."""
    geometry = feature.get("geometry")
    properties = feature.get("properties") or {}
    if geometry:
        _process_geojson_geometry(geometry, properties, waypoints, routes, tracks)


def _process_geojson_geometry(
    geometry: dict[str, Any],
    properties: dict[str, Any] | None,
    waypoints: list[Waypoint],
    routes: list[Route],
    tracks: list[Track],
) -> None:
    """Process a GeoJSON geometry and add to appropriate list."""
    geo_type = geometry.get("type")
    coords = geometry.get("coordinates", [])

    if geo_type == "Point":
        # An empty Point (e.g. WKT "POINT EMPTY") has no position to convert
        if coords:
            waypoints.append(_coords_to_waypoint(coords, properties))
    elif geo_type == "MultiPoint":
        for coord in coords:
            waypoint = _coords_to_waypoint(coord, properties)
            waypoints.append(waypoint)
    elif geo_type == "LineString":
        route = _coords_to_route(coords, properties)
        routes.append(route)
    elif geo_type == "MultiLineString":
        track = _coords_to_track(coords, properties)
        tracks.append(track)
    elif geo_type == "GeometryCollection":
        for geom in geometry.get("geometries", []):
            _process_geojson_geometry(geom, properties, waypoints, routes, tracks)
    else:
        # E.g. (Multi)Polygon, which has no GPX equivalent
        msg = f"Unsupported GeoJSON type: {geo_type}"
        raise ValueError(msg)


def _property_kwargs(
    properties: dict[str, Any] | None, keys: tuple[str, ...]
) -> dict[str, str]:
    """Return non-null GeoJSON properties as strings for the given GPX fields."""
    if not properties:
        return {}
    return {
        key: str(properties[key]) for key in keys if properties.get(key) is not None
    }


def _coords_to_waypoint(
    coords: list[float], properties: dict[str, Any] | None
) -> Waypoint:
    """Convert GeoJSON coordinates to a Waypoint."""
    if len(coords) < 2:  # noqa: PLR2004
        msg = f"Invalid position: {coords!r} (expected at least 2 coordinates)"
        raise ValueError(msg)
    lon, lat = coords[0], coords[1]
    ele = Decimal(str(coords[2])) if len(coords) > 2 else None  # noqa: PLR2004

    kwargs: dict[str, Any] = {
        "lat": Latitude(str(lat)),
        "lon": Longitude(str(lon)),
    }
    if ele is not None:
        kwargs["ele"] = ele

    kwargs.update(_property_kwargs(properties, ("name", "desc", "cmt", "sym", "type")))

    return Waypoint(**kwargs)


def _coords_to_route(
    coords: list[list[float]], properties: dict[str, Any] | None
) -> Route:
    """Convert GeoJSON LineString coordinates to a Route."""
    route_points = [_coords_to_waypoint(coord, None) for coord in coords]

    kwargs: dict[str, Any] = {"rtept": route_points}

    kwargs.update(_property_kwargs(properties, ("name", "desc", "cmt", "type")))

    return Route(**kwargs)


def _coords_to_track(
    coords: list[list[list[float]]], properties: dict[str, Any] | None
) -> Track:
    """Convert GeoJSON MultiLineString coordinates to a Track."""
    segments = []
    for line_coords in coords:
        points = [_coords_to_waypoint(coord, None) for coord in line_coords]
        segments.append(TrackSegment(trkpt=points))

    kwargs: dict[str, Any] = {"trkseg": segments}

    kwargs.update(_property_kwargs(properties, ("name", "desc", "cmt", "type")))

    return Track(**kwargs)


def _parse_wkb_geometry(wkb: bytes, offset: int) -> tuple[dict[str, Any], int]:
    """Parse a WKB geometry and return geometry dict and new offset."""
    if offset >= len(wkb):
        msg = "Invalid WKB: unexpected end of data"
        raise ValueError(msg)

    # Read byte order
    byte_order = wkb[offset]
    offset += 1

    # Determine endianness
    if byte_order == 0:
        endian = ">"  # Big endian (XDR)
    elif byte_order == 1:
        endian = "<"  # Little endian (NDR)
    else:
        msg = f"Invalid WKB byte order: {byte_order}"
        raise ValueError(msg)

    # Read geometry type
    (geom_type,) = struct.unpack(f"{endian}I", wkb[offset : offset + 4])
    offset += 4

    # EWKB: dimensions and SRID are encoded as high-bit flags
    has_z = bool(geom_type & EWKB_Z_FLAG)
    has_m = bool(geom_type & EWKB_M_FLAG)
    if geom_type & EWKB_SRID_FLAG:
        offset += 4  # Skip the SRID
    geom_type &= ~(EWKB_Z_FLAG | EWKB_M_FLAG | EWKB_SRID_FLAG)

    # ISO WKB: dimensions are encoded as type + 1000 (Z), + 2000 (M) or + 3000 (ZM)
    base_type = geom_type % WKB_Z_FLAG
    iso_flags = geom_type - base_type
    if iso_flags not in (0, WKB_Z_FLAG, WKB_M_FLAG, WKB_ZM_FLAG):
        msg = f"Unsupported WKB geometry type: {geom_type}"
        raise ValueError(msg)
    has_z = has_z or iso_flags in (WKB_Z_FLAG, WKB_ZM_FLAG)
    has_m = has_m or iso_flags in (WKB_M_FLAG, WKB_ZM_FLAG)

    return _parse_wkb_by_type(wkb, offset, endian, base_type, has_z=has_z, has_m=has_m)


def _parse_wkb_by_type(  # noqa: PLR0911, PLR0913
    wkb: bytes,
    offset: int,
    endian: str,
    base_type: int,
    *,
    has_z: bool,
    has_m: bool,
) -> tuple[dict[str, Any], int]:
    """Parse WKB geometry by type."""
    if base_type == WKB_POINT:
        return _parse_wkb_point(wkb, offset, endian, has_z=has_z, has_m=has_m)
    if base_type == WKB_LINESTRING:
        return _parse_wkb_linestring(wkb, offset, endian, has_z=has_z, has_m=has_m)
    if base_type == WKB_MULTIPOINT:
        return _parse_wkb_collection(wkb, offset, endian, "MultiPoint")
    if base_type == WKB_MULTILINESTRING:
        return _parse_wkb_collection(wkb, offset, endian, "MultiLineString")
    if base_type == WKB_GEOMETRYCOLLECTION:
        return _parse_wkb_geometrycollection(wkb, offset, endian)
    if base_type == WKB_POLYGON:
        # Skip polygon - not directly convertible to GPX
        return _parse_wkb_polygon(wkb, offset, endian, has_z=has_z, has_m=has_m)
    if base_type == WKB_MULTIPOLYGON:
        return _parse_wkb_collection(wkb, offset, endian, "MultiPolygon")

    msg = f"Unsupported WKB geometry type: {base_type}"
    raise ValueError(msg)


def _parse_wkb_coordinates(  # noqa: PLR0913
    wkb: bytes,
    offset: int,
    endian: str,
    count: int,
    *,
    has_z: bool,
    has_m: bool,
) -> tuple[list[list[float]], int]:
    """Parse ``count`` WKB coordinates, dropping M values.

    Each coordinate is ``[x, y]``, or ``[x, y, z]`` when ``has_z`` is True.
    """
    dimensions = 2 + has_z + has_m
    coord_format = f"{endian}{dimensions}d"
    coord_size = 8 * dimensions

    coords = []
    for _ in range(count):
        values = struct.unpack(coord_format, wkb[offset : offset + coord_size])
        # M (if present) always comes last, so keep the first 2 or 3 values
        coords.append(list(values[: 3 if has_z else 2]))
        offset += coord_size
    return coords, offset


def _parse_wkb_point(
    wkb: bytes,
    offset: int,
    endian: str,
    *,
    has_z: bool,
    has_m: bool,
) -> tuple[dict[str, Any], int]:
    """Parse WKB Point geometry."""
    coords, offset = _parse_wkb_coordinates(
        wkb, offset, endian, 1, has_z=has_z, has_m=has_m
    )
    geometry = {
        "type": "Point",
        "coordinates": coords[0],
    }
    return geometry, offset


def _parse_wkb_linestring(
    wkb: bytes,
    offset: int,
    endian: str,
    *,
    has_z: bool,
    has_m: bool,
) -> tuple[dict[str, Any], int]:
    """Parse WKB LineString geometry."""
    (num_points,) = struct.unpack(f"{endian}I", wkb[offset : offset + 4])
    offset += 4

    coords, offset = _parse_wkb_coordinates(
        wkb, offset, endian, num_points, has_z=has_z, has_m=has_m
    )
    geometry = {
        "type": "LineString",
        "coordinates": coords,
    }
    return geometry, offset


def _parse_wkb_polygon(
    wkb: bytes,
    offset: int,
    endian: str,
    *,
    has_z: bool,
    has_m: bool,
) -> tuple[dict[str, Any], int]:
    """Parse WKB Polygon geometry (skipped for GPX conversion)."""
    (num_rings,) = struct.unpack(f"{endian}I", wkb[offset : offset + 4])
    offset += 4

    rings = []
    for _ in range(num_rings):
        (num_points,) = struct.unpack(f"{endian}I", wkb[offset : offset + 4])
        offset += 4
        ring_coords, offset = _parse_wkb_coordinates(
            wkb, offset, endian, num_points, has_z=has_z, has_m=has_m
        )
        rings.append(ring_coords)

    geometry = {
        "type": "Polygon",
        "coordinates": rings,
    }
    return geometry, offset


def _parse_wkb_collection(
    wkb: bytes, offset: int, endian: str, geojson_type: str
) -> tuple[dict[str, Any], int]:
    """Parse a WKB MultiPoint, MultiLineString or MultiPolygon geometry.

    Each member is a complete WKB geometry with its own header (and therefore
    its own byte order and dimension flags).
    """
    (num_members,) = struct.unpack(f"{endian}I", wkb[offset : offset + 4])
    offset += 4

    coords = []
    for _ in range(num_members):
        member, offset = _parse_wkb_geometry(wkb, offset)
        coords.append(member["coordinates"])

    geometry = {
        "type": geojson_type,
        "coordinates": coords,
    }
    return geometry, offset


def _parse_wkb_geometrycollection(
    wkb: bytes, offset: int, endian: str
) -> tuple[dict[str, Any], int]:
    """Parse WKB GeometryCollection."""
    (num_geoms,) = struct.unpack(f"{endian}I", wkb[offset : offset + 4])
    offset += 4

    geometries = []
    for _ in range(num_geoms):
        geom, offset = _parse_wkb_geometry(wkb, offset)
        geometries.append(geom)

    geometry = {
        "type": "GeometryCollection",
        "geometries": geometries,
    }
    return geometry, offset


def _wkb_geometry_to_gpx(geometry: dict[str, Any], gpx_kwargs: dict[str, Any]) -> GPX:
    """Convert parsed WKB geometry to GPX."""
    return _geometry_to_gpx(geometry, gpx_kwargs)


def _wkt_inner(coords_part: str) -> str:
    """Return the content inside a single outer WKT parenthesis pair."""
    text = coords_part.strip()
    if len(text) < 2 or text[0] != "(" or text[-1] != ")":  # noqa: PLR2004
        msg = "Invalid WKT: expected parenthesized coordinates"
        raise ValueError(msg)

    depth = 0
    for index, char in enumerate(text):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                msg = "Invalid WKT: unbalanced parentheses"
                raise ValueError(msg)
            if depth == 0 and index != len(text) - 1:
                msg = "Invalid WKT: trailing content after coordinates"
                raise ValueError(msg)
    if depth != 0:
        msg = "Invalid WKT: unbalanced parentheses"
        raise ValueError(msg)
    return text[1:-1].strip()


def _split_wkt_header(header: str) -> tuple[str, str]:
    """Split a WKT header into its geometry type and dimension suffix."""
    type_part = header.rstrip("ZM")
    dimension = header[len(type_part) :]
    if dimension not in {"", "Z", "M", "ZM"}:
        msg = f"Invalid WKT dimension in header: {header!r}"
        raise ValueError(msg)
    return type_part.strip(), dimension


def _parse_wkt_empty(wkt: str) -> dict[str, Any]:
    """Parse an empty WKT geometry, rejecting unknown geometry types."""
    upper_wkt = wkt.upper()
    type_part, _ = _split_wkt_header(upper_wkt[: -len("EMPTY")].strip())
    if type_part not in _WKT_TYPE_MAP:
        msg = f"Unsupported WKT geometry type: {type_part}"
        raise ValueError(msg)
    return {"type": _WKT_TYPE_MAP[type_part], "coordinates": []}


def _parse_wkt(  # noqa: PLR0911
    wkt: str, *, default_dimension: str | None = None
) -> dict[str, Any]:
    """Parse WKT string into geometry dict."""
    wkt = wkt.strip()

    # Extract geometry type
    paren_idx = wkt.find("(")
    if paren_idx == -1:
        if wkt.upper().endswith("EMPTY"):
            return _parse_wkt_empty(wkt)
        msg = f"Invalid WKT: {wkt}"
        raise ValueError(msg)

    header = wkt[:paren_idx].strip().upper()
    coords_part = wkt[paren_idx:]
    _wkt_inner(coords_part)

    type_part, dimensions = _split_wkt_header(header)
    # None means no declared dimension, so coordinate arity can imply Z.
    dimension = dimensions or default_dimension

    geojson_type = _wkt_type_to_geojson(type_part)

    if geojson_type == "Point":
        return _parse_wkt_point(coords_part, dimension)
    if geojson_type == "LineString":
        return _parse_wkt_linestring(coords_part, dimension)
    if geojson_type == "Polygon":
        return _parse_wkt_polygon(coords_part, dimension)
    if geojson_type == "MultiPoint":
        return _parse_wkt_multipoint(coords_part, dimension)
    if geojson_type == "MultiLineString":
        return _parse_wkt_multilinestring(coords_part, dimension)
    if geojson_type == "MultiPolygon":
        return _parse_wkt_multipolygon(coords_part, dimension)
    if geojson_type == "GeometryCollection":
        return _parse_wkt_geometrycollection(coords_part, dimension=dimension)

    msg = f"Unsupported WKT geometry type: {type_part}"
    raise ValueError(msg)


def _wkt_type_to_geojson(wkt_type: str) -> str:
    """Convert WKT type name to GeoJSON type name."""
    return _WKT_TYPE_MAP.get(wkt_type.strip(), wkt_type)


def _parse_wkt_coords(coords_str: str, dimension: str | None) -> list[float]:
    """Parse a coordinate tuple and enforce its declared dimensionality.

    Unmarked WKT retains support for 2D, 3D and 4D coordinates. Declared Z/M
    dimensions require three ordinates and ZM requires four.
    """
    parts = coords_str.strip().split()
    if dimension is None:
        expected_arities = (2, 3, 4)
        expected = "2, 3, or 4"
    elif dimension == "ZM":
        expected_arities = (4,)
        expected = "4"
    else:
        expected_arities = (3,)
        expected = "3"
    if len(parts) not in expected_arities:
        dimension_text = f" for dimension {dimension}" if dimension else ""
        msg = (
            f"Invalid WKT coordinate: {coords_str!r} "
            f"(expected {expected} values{dimension_text})"
        )
        raise ValueError(msg)
    try:
        values = [float(part) for part in parts]
    except ValueError as exc:
        msg = f"Invalid WKT coordinate: {coords_str!r} (not numeric)"
        raise ValueError(msg) from exc
    coords = values[:2]
    if (dimension is None or "Z" in dimension) and len(values) > 2:  # noqa: PLR2004
        coords.append(values[2])
    return coords


def _parse_wkt_point(coords_part: str, dimension: str | None) -> dict[str, Any]:
    """Parse WKT POINT."""
    inner = _wkt_inner(coords_part)
    coords = _parse_wkt_coords(inner, dimension)
    return {"type": "Point", "coordinates": coords}


def _parse_wkt_linestring(coords_part: str, dimension: str | None) -> dict[str, Any]:
    """Parse WKT LINESTRING."""
    inner = _wkt_inner(coords_part)
    coords = [_parse_wkt_coords(c.strip(), dimension) for c in inner.split(",")]
    return {"type": "LineString", "coordinates": coords}


def _parse_wkt_polygon(coords_part: str, dimension: str | None) -> dict[str, Any]:
    """Parse WKT POLYGON."""
    # Find all ring coordinates within nested parentheses
    rings = _extract_nested_coords(coords_part)
    parsed_rings = []
    for ring in rings:
        coords = [_parse_wkt_coords(c.strip(), dimension) for c in ring.split(",")]
        parsed_rings.append(coords)
    return {"type": "Polygon", "coordinates": parsed_rings}


def _parse_wkt_multipoint(coords_part: str, dimension: str | None) -> dict[str, Any]:
    """Parse WKT MULTIPOINT."""
    coords = []
    parenthesized: bool | None = None
    for member in _split_wkt_members(coords_part):
        point = member.strip()
        if point.upper() == "EMPTY":
            continue
        if not point:
            msg = "Invalid WKT: empty MULTIPOINT member"
            raise ValueError(msg)
        if point.startswith("(") or point.endswith(")"):
            inner = _wkt_inner(point)
            if inner.upper() == "EMPTY":
                msg = "Invalid WKT: only bare EMPTY is allowed as a MULTIPOINT member"
                raise ValueError(msg)
            if parenthesized is False:
                msg = "Invalid WKT: mixed parenthesized and bare MULTIPOINT members"
                raise ValueError(msg)
            parenthesized = True
            coords.append(_parse_wkt_coords(inner, dimension))
        else:
            if parenthesized is True:
                msg = "Invalid WKT: mixed parenthesized and bare MULTIPOINT members"
                raise ValueError(msg)
            parenthesized = False
            coords.append(_parse_wkt_coords(point, dimension))
    return {"type": "MultiPoint", "coordinates": coords}


def _parse_wkt_multilinestring(
    coords_part: str, dimension: str | None
) -> dict[str, Any]:
    """Parse WKT MULTILINESTRING."""
    coords = []
    for member in _split_wkt_members(coords_part):
        line = member.strip()
        if line.upper() == "EMPTY":
            coords.append([])
            continue
        if not line.startswith("(") or not line.endswith(")"):
            msg = f"Invalid WKT MULTILINESTRING member: {member!r}"
            raise ValueError(msg)
        inner = line[1:-1].strip()
        line_coords = [
            _parse_wkt_coords(c.strip(), dimension) for c in inner.split(",")
        ]
        coords.append(line_coords)
    return {"type": "MultiLineString", "coordinates": coords}


def _parse_wkt_multipolygon(coords_part: str, dimension: str | None) -> dict[str, Any]:
    """Parse WKT MULTIPOLYGON."""
    # MultiPolygon has triple-nested parentheses
    # We need to extract polygon groups first
    inner = _wkt_inner(coords_part)
    polygons = []

    depth = 0
    current = []
    for char in inner:
        if char == "(":
            depth += 1
            if depth > 1:
                current.append(char)
        elif char == ")":
            depth -= 1
            if depth >= 1:
                current.append(char)
            if depth == 1:
                poly_str = "(" + "".join(current) + ")"
                rings = _extract_nested_coords(poly_str)
                parsed_rings = []
                for ring in rings:
                    coords = [
                        _parse_wkt_coords(c.strip(), dimension) for c in ring.split(",")
                    ]
                    parsed_rings.append(coords)
                polygons.append(parsed_rings)
                current = []
        elif depth > 1 or (depth == 1 and char != ","):
            current.append(char)

    return {"type": "MultiPolygon", "coordinates": polygons}


def _parse_wkt_geometrycollection(
    coords_part: str, *, dimension: str | None
) -> dict[str, Any]:
    """Parse WKT GEOMETRYCOLLECTION."""
    geometries = []
    for member in _split_wkt_members(coords_part):
        geometry = _parse_wkt(member, default_dimension=dimension)
        if member.rstrip().upper().endswith("EMPTY") and geometry["type"] in {
            "Point",
            "LineString",
            "MultiPoint",
            "MultiLineString",
            "GeometryCollection",
        }:
            continue
        geometries.append(geometry)
    return {"type": "GeometryCollection", "geometries": geometries}


def _split_wkt_members(coords_part: str) -> list[str]:
    """Split a WKT member list at commas outside nested parentheses."""
    inner = _wkt_inner(coords_part)
    if not inner:
        msg = "Invalid WKT: empty member list"
        raise ValueError(msg)

    members = []
    depth = start = 0
    for index, char in enumerate(inner):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                msg = "Invalid WKT: unbalanced parentheses"
                raise ValueError(msg)
        elif char == "," and depth == 0:
            members.append(inner[start:index])
            start = index + 1
    if depth != 0:
        msg = "Invalid WKT: unbalanced parentheses"
        raise ValueError(msg)
    members.append(inner[start:])
    return members


def _extract_nested_coords(coords_part: str) -> list[str]:
    """Extract coordinate groups from nested parentheses."""
    inner = _wkt_inner(coords_part)
    groups = []
    depth = 0
    current = []

    for char in inner:
        if char == "(":
            depth += 1
            if depth > 1:
                current.append(char)
        elif char == ")":
            depth -= 1
            if depth < 0:
                msg = "Invalid WKT: unbalanced parentheses"
                raise ValueError(msg)
            if depth >= 1:
                current.append(char)
            if depth == 0 and current:
                groups.append("".join(current).strip())
                current = []
        elif depth >= 1:
            current.append(char)

    # Handle case where there's no nested parens (e.g., simple linestring)
    if not groups and inner:
        groups = [inner]

    return groups


def _wkt_geometry_to_gpx(geometry: dict[str, Any], gpx_kwargs: dict[str, Any]) -> GPX:
    """Convert parsed WKT geometry to GPX."""
    return _geometry_to_gpx(geometry, gpx_kwargs)
