"""gpx is a zero-dependency, pure Python package for reading, manipulating, writing and converting GPX files."""

from .base import GeoGPXModel, GPXModel
from .bounds import Bounds
from .convert import from_geo_interface, from_string, from_wkb, from_wkt
from .copyright import Copyright
from .email import Email
from .extensions import Extensions
from .gpx import GPX
from .io import convert_file, detect_format, read_geojson, read_gpx, read_kml
from .link import Link
from .metadata import Metadata
from .mixins import LocationMatch
from .operations import (
    crop,
    crop_at_distance,
    fill_missing_elevations,
    filter_points,
    merge,
    reduce_precision,
    reverse,
    rotate,
    shift_time,
    simplify,
    smooth,
    split,
    split_at_distances,
    strip_extensions,
    strip_metadata,
    trim,
)
from .person import Person
from .route import Route
from .track import Track
from .track_segment import TrackSegment
from .types import Degrees, DGPSStation, Fix, Latitude, Longitude, Year
from .validation import (
    InvalidGPXError,
    Severity,
    ValidationIssue,
    ValidationResult,
    validate,
    validate_text,
)
from .waypoint import Waypoint

__all__ = [
    "GPX",
    "Bounds",
    "Copyright",
    "DGPSStation",
    "Degrees",
    "Email",
    "Extensions",
    "Fix",
    "GPXModel",
    "GeoGPXModel",
    "InvalidGPXError",
    "Latitude",
    "Link",
    "LocationMatch",
    "Longitude",
    "Metadata",
    "Person",
    "Route",
    "Severity",
    "Track",
    "TrackSegment",
    "ValidationIssue",
    "ValidationResult",
    "Waypoint",
    "Year",
    "convert_file",
    "crop",
    "crop_at_distance",
    "detect_format",
    "fill_missing_elevations",
    "filter_points",
    "from_geo_interface",
    "from_string",
    "from_wkb",
    "from_wkt",
    "merge",
    "read_geojson",
    "read_gpx",
    "read_kml",
    "reduce_precision",
    "reverse",
    "rotate",
    "shift_time",
    "simplify",
    "smooth",
    "split",
    "split_at_distances",
    "strip_extensions",
    "strip_metadata",
    "trim",
    "validate",
    "validate_text",
]
