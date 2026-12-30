"""Operations for editing and merging GPX models.

This module provides the operations behind the ``gpx edit`` and ``gpx merge``
CLI commands as a reusable, importable API.

All operations are pure: they never mutate the input, but return a new
:class:`~gpx.gpx.GPX` instance (with new point, route and track lists) instead.
Unchanged waypoints, routes, tracks and extensions are shared with the input
rather than copied. Namespace mappings (``nsmap``) and extensions are preserved.
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import replace
from decimal import Decimal, localcontext
from itertools import pairwise
from math import cos, isfinite, pi, radians, sqrt
from typing import TYPE_CHECKING, Literal, cast

from .bounds import Bounds
from .gpx import GPX
from .types import Latitude, Longitude

if TYPE_CHECKING:
    import datetime as dt
    from collections.abc import Callable, Iterable, Iterator, Sequence

    from .route import Route
    from .track import Track
    from .track_segment import TrackSegment
    from .waypoint import Waypoint


def _decimal_mean(values: Sequence[Decimal]) -> Decimal:
    """Return the arithmetic mean of ``values``, computed in decimal arithmetic.

    Averaging in binary floating point would introduce rounding artifacts into
    the result, because most decimal fractions cannot be represented exactly
    as a float.

    Args:
        values: The values to average. Must not be empty.

    Returns:
        The arithmetic mean of the values.

    """
    return sum(values, Decimal(0)) / len(values)


def _round_decimal(value: Decimal, places: int) -> Decimal:
    """Round a decimal value to ``places`` decimal places.

    The rounding is done in decimal arithmetic, so a value that is exactly
    halfway between two results is rounded based on its decimal value and not
    on the binary float it would be converted to. Trailing zeros are dropped,
    so the result keeps the shortest representation that is still exact.

    Args:
        value: The value to round.
        places: The number of decimal places to keep. Negative values round to
            tens, hundreds and so on.

    Returns:
        The rounded value.

    """
    with localcontext() as context:
        # Rounding to more decimal places than the context precision holds
        # raises, so give it enough room for the scaled result.
        context.prec = max(context.prec, len(value.as_tuple().digits) + abs(places) + 2)
        rounded = format(round(value, places), "f")
    if "." in rounded:
        rounded = rounded.rstrip("0")
        if rounded.endswith("."):
            rounded += "0"
    return Decimal(rounded)


def _refresh_bounds(gpx: GPX) -> GPX:
    """Return ``gpx`` with its metadata bounds recomputed from its points.

    Operations that drop or move points call this so the ``<bounds>`` element
    keeps describing the extent of the coordinates in the file. Bounds are only
    recomputed when present, and removed when no points remain.
    """
    metadata = gpx.metadata
    if metadata is None or metadata.bounds is None:
        return gpx

    points = [
        *gpx.wpt,
        *(point for route in gpx.rte for point in route.rtept),
        *(
            point
            for track in gpx.trk
            for segment in track.trkseg
            for point in segment.trkpt
        ),
    ]
    bounds = (
        Bounds(
            minlat=min(point.lat for point in points),
            minlon=min(point.lon for point in points),
            maxlat=max(point.lat for point in points),
            maxlon=max(point.lon for point in points),
        )
        if points
        else None
    )
    return replace(gpx, metadata=replace(metadata, bounds=bounds))


def filter_points(gpx: GPX, predicate: Callable[[Waypoint], bool]) -> GPX:
    """Return a new GPX with each point list filtered by ``predicate``.

    Waypoints, route points and track points for which ``predicate`` returns
    False are dropped. Routes, track segments and tracks that end up empty
    are dropped as well. Metadata bounds (if present) are recomputed.

    Args:
        gpx: The GPX instance to filter.
        predicate: A callable that returns True for points to keep.

    Returns:
        A new GPX instance with the filtered points.

    Example:
        >>> from gpx import filter_points, read_gpx
        >>> gpx = read_gpx("path/to/file.gpx")
        >>> with_ele = filter_points(gpx, lambda point: point.ele is not None)

    """
    new_wpt = [w for w in gpx.wpt if predicate(w)]

    new_rte: list[Route] = []
    for route in gpx.rte:
        kept = [p for p in route.rtept if predicate(p)]
        if kept:
            new_rte.append(replace(route, rtept=kept))

    new_trk: list[Track] = []
    for track in gpx.trk:
        new_trkseg = [
            replace(segment, trkpt=kept)
            for segment in track.trkseg
            if (kept := [p for p in segment.trkpt if predicate(p)])
        ]
        if new_trkseg:
            new_trk.append(replace(track, trkseg=new_trkseg))

    return _refresh_bounds(replace(gpx, wpt=new_wpt, rte=new_rte, trk=new_trk))


def _map_points(gpx: GPX, transform: Callable[[Waypoint], Waypoint]) -> GPX:
    """Return a new GPX with ``transform`` applied to every point.

    Waypoints, route points and track points are all transformed. The
    structure of the GPX (routes, tracks, segments) is left unchanged.
    Metadata bounds (if present) are recomputed.
    """
    new_wpt = [transform(w) for w in gpx.wpt]
    new_rte = [
        replace(route, rtept=[transform(p) for p in route.rtept]) for route in gpx.rte
    ]
    new_trk = [
        replace(
            track,
            trkseg=[
                replace(segment, trkpt=[transform(p) for p in segment.trkpt])
                for segment in track.trkseg
            ],
        )
        for track in gpx.trk
    ]
    return _refresh_bounds(replace(gpx, wpt=new_wpt, rte=new_rte, trk=new_trk))


def crop(
    gpx: GPX,
    *,
    min_lat: float | None = None,
    max_lat: float | None = None,
    min_lon: float | None = None,
    max_lon: float | None = None,
) -> GPX:
    """Crop a GPX to a geographic bounding box.

    Points outside the given bounds are dropped. Bounds that are None are
    not enforced. Routes, track segments and tracks that end up empty are
    dropped as well.

    Args:
        gpx: The GPX instance to crop.
        min_lat: Minimum latitude. Defaults to None (no minimum).
        max_lat: Maximum latitude. Defaults to None (no maximum).
        min_lon: Minimum longitude. Defaults to None (no minimum).
        max_lon: Maximum longitude. Defaults to None (no maximum).

    Returns:
        A new GPX instance cropped to the given bounds.

    Example:
        >>> from gpx import crop, read_gpx
        >>> gpx = read_gpx("path/to/file.gpx")
        >>> cropped = crop(gpx, min_lat=52.0, max_lat=53.0)

    """

    def is_in_bounds(point: Waypoint) -> bool:
        lat, lon = point.lat, point.lon
        if min_lat is not None and lat < min_lat:
            return False
        if max_lat is not None and lat > max_lat:
            return False
        if min_lon is not None and lon < min_lon:
            return False
        return not (max_lon is not None and lon > max_lon)

    return filter_points(gpx, is_in_bounds)


def _track_segments_with_distances(
    track: Track, cumulative_distances: list[float]
) -> Iterator[tuple[TrackSegment, list[float]]]:
    """Yield each segment paired with its slice of cumulative track distances."""
    offset = 0
    for segment in track.trkseg:
        next_offset = offset + len(segment.trkpt)
        segment_distances = cumulative_distances[offset:next_offset]
        offset = next_offset
        yield segment, segment_distances


def crop_at_distance(gpx: GPX, *, max_distance: float) -> GPX:
    """Crop routes and tracks at a cumulative distance.

    Each route and track is cropped independently. Recorded points up to and
    including ``max_distance`` are kept; later points are dropped without
    interpolating a new boundary point. Waypoints are left unchanged, and
    empty routes, track segments and tracks are dropped. Metadata bounds (if
    present) are recomputed.

    Args:
        gpx: The GPX instance to crop.
        max_distance: Maximum cumulative distance in metres to keep.

    Returns:
        A new GPX instance cropped at the given distance.

    Raises:
        ValueError: If ``max_distance`` is negative or not finite.

    Example:
        >>> from gpx import crop_at_distance, read_gpx
        >>> gpx = read_gpx("path/to/file.gpx")
        >>> cropped = crop_at_distance(gpx, max_distance=20_000)

    """
    if not isfinite(max_distance) or max_distance < 0:
        msg = f"max_distance must be finite and non-negative, got {max_distance}"
        raise ValueError(msg)

    new_rte: list[Route] = []
    for route in gpx.rte:
        kept = route.rtept[: bisect_right(route.cumulative_distances, max_distance)]
        if kept:
            new_rte.append(replace(route, rtept=kept))

    new_trk: list[Track] = []
    for track in gpx.trk:
        cumulative_distances = track.cumulative_distances
        new_trkseg: list[TrackSegment] = []
        for segment, segment_distances in _track_segments_with_distances(
            track, cumulative_distances
        ):
            kept = segment.trkpt[: bisect_right(segment_distances, max_distance)]
            if kept:
                new_trkseg.append(replace(segment, trkpt=kept))
        if new_trkseg:
            new_trk.append(replace(track, trkseg=new_trkseg))

    return _refresh_bounds(replace(gpx, wpt=list(gpx.wpt), rte=new_rte, trk=new_trk))


def trim(
    gpx: GPX,
    *,
    start: dt.datetime | None = None,
    end: dt.datetime | None = None,
) -> GPX:
    """Trim a GPX to a date/time range.

    Points with a timestamp outside the given range are dropped; points
    without a timestamp are kept. Routes, track segments and tracks that
    end up empty are dropped as well.

    Args:
        gpx: The GPX instance to trim.
        start: Start of the time range. Defaults to None (no start).
        end: End of the time range. Defaults to None (no end).

    Returns:
        A new GPX instance trimmed to the given time range.

    Example:
        >>> import datetime as dt
        >>> from gpx import read_gpx, trim
        >>> gpx = read_gpx("path/to/file.gpx")
        >>> trimmed = trim(gpx, start=dt.datetime(2024, 1, 1, tzinfo=dt.UTC))

    """

    def is_in_time_range(point: Waypoint) -> bool:
        if point.time is None:
            return True  # Keep points without timestamps
        if start is not None and point.time < start:
            return False
        return not (end is not None and point.time > end)

    return filter_points(gpx, is_in_time_range)


def reverse(gpx: GPX, *, routes: bool = True, tracks: bool = True) -> GPX:
    """Reverse the routes and/or tracks of a GPX.

    For tracks, both the order of the segments and the order of the points
    within each segment are reversed.

    Args:
        gpx: The GPX instance to reverse.
        routes: Whether to reverse the routes. Defaults to True.
        tracks: Whether to reverse the tracks. Defaults to True.

    Returns:
        A new GPX instance with the routes and/or tracks reversed.

    Example:
        >>> from gpx import read_gpx, reverse
        >>> gpx = read_gpx("path/to/file.gpx")
        >>> reversed_gpx = reverse(gpx)

    """
    new_rte = list(gpx.rte)
    new_trk = list(gpx.trk)

    if routes:
        new_rte = [
            replace(route, rtept=list(reversed(route.rtept))) for route in gpx.rte
        ]

    if tracks:
        new_trk = [
            replace(
                track,
                trkseg=[
                    replace(segment, trkpt=list(reversed(segment.trkpt)))
                    for segment in reversed(track.trkseg)
                ],
            )
            for track in gpx.trk
        ]

    return replace(gpx, rte=new_rte, trk=new_trk)


def rotate(
    gpx: GPX,
    offset: int,
    *,
    routes: bool = True,
    tracks: bool = True,
) -> GPX:
    """Rotate the points of routes and/or tracks by a point offset.

    A positive offset moves the starting point forward through the point list;
    a negative offset moves it backward. Offsets are wrapped modulo the number
    of points, so values larger than a point list are valid. Each route and
    each track segment is rotated independently, preserving the track's
    segment order and structure. Waypoints are left unchanged.

    Args:
        gpx: The GPX instance to rotate.
        offset: The number of points to rotate by (may be negative).
        routes: Whether to rotate the routes. Defaults to True.
        tracks: Whether to rotate the tracks. Defaults to True.

    Returns:
        A new GPX instance with the selected point lists rotated.

    Example:
        >>> from gpx import read_gpx, rotate
        >>> gpx = read_gpx("path/to/file.gpx")
        >>> rotated = rotate(gpx, offset=-100)

    """

    def rotate_points(points: list[Waypoint]) -> list[Waypoint]:
        if not points:
            return []
        normalized_offset = offset % len(points)
        return points[normalized_offset:] + points[:normalized_offset]

    new_rte = list(gpx.rte)
    new_trk = list(gpx.trk)

    if routes:
        new_rte = [
            replace(route, rtept=rotate_points(route.rtept)) for route in gpx.rte
        ]

    if tracks:
        new_trk = [
            replace(
                track,
                trkseg=[
                    replace(segment, trkpt=rotate_points(segment.trkpt))
                    for segment in track.trkseg
                ],
            )
            for track in gpx.trk
        ]

    return replace(gpx, rte=new_rte, trk=new_trk)


def strip_metadata(  # noqa: PLR0913
    gpx: GPX,
    *,
    name: bool = False,
    desc: bool = False,
    author: bool = False,
    copyright: bool = False,  # noqa: A002
    time: bool = False,
    keywords: bool = False,
    links: bool = False,
) -> GPX:
    """Strip metadata (fields) from a GPX.

    When no field flags are given, the entire metadata element is removed.
    Otherwise, only the selected fields are removed from the metadata.

    Args:
        gpx: The GPX instance to strip metadata from.
        name: Whether to strip the metadata name. Defaults to False.
        desc: Whether to strip the metadata description. Defaults to False.
        author: Whether to strip the metadata author. Defaults to False.
        copyright: Whether to strip the metadata copyright. Defaults to False.
        time: Whether to strip the metadata time. Defaults to False.
        keywords: Whether to strip the metadata keywords. Defaults to False.
        links: Whether to strip the metadata links. Defaults to False.

    Returns:
        A new GPX instance with the metadata (fields) stripped.

    Example:
        >>> from gpx import read_gpx, strip_metadata
        >>> gpx = read_gpx("path/to/file.gpx")
        >>> anonymous = strip_metadata(gpx, author=True, copyright=True)
        >>> bare = strip_metadata(gpx)  # removes all metadata

    """
    if not any((name, desc, author, copyright, time, keywords, links)):
        return replace(gpx, metadata=None)

    metadata = gpx.metadata
    if metadata is None:
        return replace(gpx)

    if name:
        metadata = replace(metadata, name=None)
    if desc:
        metadata = replace(metadata, desc=None)
    if author:
        metadata = replace(metadata, author=None)
    if copyright:
        metadata = replace(metadata, copyright=None)
    if time:
        metadata = replace(metadata, time=None)
    if keywords:
        metadata = replace(metadata, keywords=None)
    if links:
        metadata = replace(metadata, link=[])
    return replace(gpx, metadata=metadata)


def reduce_precision(
    gpx: GPX,
    *,
    coordinate_precision: int | None = None,
    elevation_precision: int | None = None,
) -> GPX:
    """Reduce the precision of the coordinates and/or elevations of a GPX.

    Args:
        gpx: The GPX instance to reduce the precision of.
        coordinate_precision: Number of decimal places for lat/lon
            coordinates. Defaults to None (unchanged).
        elevation_precision: Number of decimal places for elevations.
            Defaults to None (unchanged).

    Returns:
        A new GPX instance with the precision reduced.

    Example:
        >>> from gpx import read_gpx, reduce_precision
        >>> gpx = read_gpx("path/to/file.gpx")
        >>> reduced = reduce_precision(gpx, coordinate_precision=6)

    """

    def round_point(point: Waypoint) -> Waypoint:
        if coordinate_precision is None and elevation_precision is None:
            return point
        new_lat = (
            Latitude(str(_round_decimal(point.lat, coordinate_precision)))
            if coordinate_precision is not None
            else point.lat
        )
        new_lon = (
            Longitude(str(_round_decimal(point.lon, coordinate_precision)))
            if coordinate_precision is not None
            else point.lon
        )
        new_ele = (
            _round_decimal(point.ele, elevation_precision)
            if elevation_precision is not None and point.ele is not None
            else point.ele
        )
        return replace(point, lat=new_lat, lon=new_lon, ele=new_ele)

    return _map_points(gpx, round_point)


def split(
    gpx: GPX,
    *,
    time_gap: dt.timedelta | None = None,
    distance_gap: float | None = None,
) -> GPX:
    """Split track segments at time and/or distance gaps.

    Each track segment is split into multiple segments wherever the gap
    between two consecutive track points exceeds ``time_gap`` and/or
    ``distance_gap``. This is useful when a GPS device kept recording
    across a pause or signal loss, since the GPX 1.1 specification calls
    for a new track segment for each continuous span of track data.

    Points without a timestamp never trigger a time-based split. Each
    resulting segment keeps the original segment's extensions. Waypoints
    and routes are left unchanged.

    Args:
        gpx: The GPX instance to split.
        time_gap: Split where the time between consecutive points exceeds
            this duration. Defaults to None (no time-based splitting).
        distance_gap: Split where the distance between consecutive points
            exceeds this many metres. Defaults to None (no distance-based
            splitting).

    Returns:
        A new GPX instance with the track segments split.

    Raises:
        ValueError: If neither ``time_gap`` nor ``distance_gap`` is given.

    Example:
        >>> import datetime as dt
        >>> from gpx import read_gpx, split
        >>> gpx = read_gpx("path/to/file.gpx")
        >>> split_gpx = split(gpx, time_gap=dt.timedelta(minutes=10))

    """
    if time_gap is None and distance_gap is None:
        msg = "At least one of time_gap or distance_gap must be given"
        raise ValueError(msg)

    def is_gap(prev: Waypoint, point: Waypoint) -> bool:
        if (
            time_gap is not None
            and prev.time is not None
            and point.time is not None
            and point.time - prev.time > time_gap
        ):
            return True
        return distance_gap is not None and prev.distance_to(point) > distance_gap

    new_trk: list[Track] = []
    for track in gpx.trk:
        new_trkseg: list[TrackSegment] = []
        for segment in track.trkseg:
            if not segment.trkpt:
                new_trkseg.append(segment)
                continue
            parts: list[list[Waypoint]] = [[]]
            for point in segment.trkpt:
                if parts[-1] and is_gap(parts[-1][-1], point):
                    parts.append([])
                parts[-1].append(point)
            new_trkseg.extend(replace(segment, trkpt=part) for part in parts)
        new_trk.append(replace(track, trkseg=new_trkseg))

    return replace(gpx, trk=new_trk)


_MAX_PERCENTAGE = 100


def _validate_distance_cuts(cuts: Sequence[float], *, percentages: bool) -> None:
    """Validate distance or percentage cuts for ``split_at_distances``."""
    label = "percentages" if percentages else "distances"
    if not cuts:
        msg = f"At least one entry in {label} must be given"
        raise ValueError(msg)
    for cut in cuts:
        if not isfinite(cut) or cut <= 0 or (percentages and cut >= _MAX_PERCENTAGE):
            requirement = "between 0 and 100" if percentages else "greater than 0"
            msg = f"Each {label} entry must be finite and {requirement}, got {cut}"
            raise ValueError(msg)
    if any(first >= second for first, second in pairwise(cuts)):
        msg = f"{label} must be strictly increasing"
        raise ValueError(msg)


def _split_points_at_distances(
    points: list[Waypoint],
    cumulative_distances: Sequence[float],
    cuts: Sequence[float],
) -> list[list[Waypoint]]:
    """Split points at recorded-distance boundaries without dropping legs.

    The last point before each cut is duplicated at the start of the next
    part. Cuts at or before the first point, at or beyond the last point, or
    at the same recorded boundary as an earlier cut do not add another part.
    """
    parts: list[list[Waypoint]] = []
    start = 0
    last_boundary = -1
    for cut in cuts:
        if cut <= cumulative_distances[0]:
            continue
        index = bisect_right(cumulative_distances, cut)
        boundary = index - 1
        if index >= len(points) or boundary <= last_boundary:
            continue
        parts.append(points[start:index])
        start = boundary
        last_boundary = boundary
    parts.append(points[start:])
    return parts


def split_at_distances(
    gpx: GPX,
    *,
    distances: Sequence[float] | None = None,
    percentages: Sequence[float] | None = None,
) -> GPX:
    """Split routes and track segments at cumulative distances.

    Routes are split into multiple routes. Tracks retain their existing
    segment boundaries, with additional segments introduced at the cuts.
    Each route and track is measured independently, and waypoints are left
    unchanged. The last recorded point before a cut is duplicated at the
    start of the next part so that no leg or distance is lost. Aggregate
    ``total_duration`` is preserved when all original and resulting endpoints
    have timestamps. Since ``total_duration`` returns zero when either
    endpoint is untimed, splitting data with missing timestamps can change
    the reported aggregate duration. Consequently, cuts between the same pair
    of recorded points produce only one boundary. Cuts at or beyond a route's
    or track's total distance leave that container unsplit.

    Args:
        gpx: The GPX instance to split.
        distances: Strictly increasing cumulative distances in metres. Exactly
            one of ``distances`` and ``percentages`` must be given.
        percentages: Strictly increasing percentages of each route's or
            track's total distance, between 0 and 100 (exclusive).

    Returns:
        A new GPX instance split at the given distances or percentages.

    Raises:
        ValueError: If both or neither cut sequence is given, a sequence is
            empty, or its values are not finite, positive and strictly
            increasing. Percentage values must also be less than 100.

    Example:
        >>> from gpx import read_gpx, split_at_distances
        >>> gpx = read_gpx("path/to/file.gpx")
        >>> # 5% warm-up, 92% exercise and 3% cool-down
        >>> split_gpx = split_at_distances(gpx, percentages=[5, 97])

    """
    if (distances is None) == (percentages is None):
        msg = "Exactly one of distances or percentages must be given"
        raise ValueError(msg)

    cut_values = (
        distances if distances is not None else cast("Sequence[float]", percentages)
    )
    _validate_distance_cuts(cut_values, percentages=percentages is not None)

    def cuts_for(total_distance: float) -> Sequence[float]:
        if percentages is not None:
            return [total_distance * cut / _MAX_PERCENTAGE for cut in cut_values]
        return cut_values

    new_rte: list[Route] = []
    for route in gpx.rte:
        if not route.rtept:
            new_rte.append(route)
            continue
        parts = _split_points_at_distances(
            route.rtept,
            route.cumulative_distances,
            cuts_for(route.total_distance),
        )
        new_rte.extend(replace(route, rtept=part) for part in parts)

    new_trk: list[Track] = []
    for track in gpx.trk:
        cumulative_distances = track.cumulative_distances
        track_cuts = cuts_for(track.total_distance)
        new_trkseg: list[TrackSegment] = []
        for segment, segment_distances in _track_segments_with_distances(
            track, cumulative_distances
        ):
            if not segment.trkpt:
                new_trkseg.append(segment)
                continue
            parts = _split_points_at_distances(
                segment.trkpt, segment_distances, track_cuts
            )
            new_trkseg.extend(replace(segment, trkpt=part) for part in parts)
        new_trk.append(replace(track, trkseg=new_trkseg))

    return replace(gpx, wpt=list(gpx.wpt), rte=new_rte, trk=new_trk)


#: Earth radius (in metres) used for planar projections, matching
#: :meth:`~gpx.waypoint.Waypoint.distance_to`.
_EARTH_RADIUS = 6_378_137


def _perpendicular_distance(point: Waypoint, start: Waypoint, end: Waypoint) -> float:
    """Return the distance (in metres) from ``point`` to the ``start``-``end`` segment.

    Uses a local equirectangular projection centered on ``start``, which is
    accurate for the small extents typical of GPS tracks, including tracks
    crossing the antimeridian.
    """
    lat0 = radians(float(start.lat))
    lon0 = radians(float(start.lon))
    cos_lat0 = cos(lat0)

    def project(p: Waypoint) -> tuple[float, float]:
        # Use the local longitude displacement across the +/-180 degree seam,
        # not a nearly full-circle displacement for a short dateline crossing.
        delta_lon = (radians(float(p.lon)) - lon0 + pi) % (2 * pi) - pi
        x = delta_lon * cos_lat0 * _EARTH_RADIUS
        y = (radians(float(p.lat)) - lat0) * _EARTH_RADIUS
        return x, y

    px, py = project(point)
    ex, ey = project(end)  # start projects to (0, 0)

    segment_length_sq = ex * ex + ey * ey
    if segment_length_sq == 0:
        return sqrt(px * px + py * py)

    # Clamp the projection of the point onto the segment to its endpoints
    t = max(0.0, min(1.0, (px * ex + py * ey) / segment_length_sq))
    dx = px - t * ex
    dy = py - t * ey
    return sqrt(dx * dx + dy * dy)


def _ramer_douglas_peucker(points: list[Waypoint], tolerance: float) -> list[Waypoint]:
    """Simplify a list of points with the Ramer-Douglas-Peucker algorithm.

    Uses an explicit stack instead of recursion to handle long tracks.
    """
    if len(points) < 3:  # noqa: PLR2004
        return list(points)

    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        start, end = stack.pop()
        max_distance = 0.0
        index = start
        for i in range(start + 1, end):
            distance = _perpendicular_distance(points[i], points[start], points[end])
            if distance > max_distance:
                max_distance = distance
                index = i
        if max_distance > tolerance:
            keep[index] = True
            stack.append((start, index))
            stack.append((index, end))

    return [point for point, kept in zip(points, keep, strict=True) if kept]


def simplify(gpx: GPX, tolerance: float) -> GPX:
    """Simplify the tracks and routes of a GPX.

    Reduces the number of route points and track points using the
    Ramer-Douglas-Peucker algorithm: points closer than ``tolerance`` to the
    line between their surviving neighbors are dropped, while the overall
    shape is preserved. The first and last point of each route and track
    segment are always kept. Waypoints are left unchanged.

    Args:
        gpx: The GPX instance to simplify.
        tolerance: The maximum allowed deviation (in metres) of a dropped
            point from the simplified line.

    Returns:
        A new GPX instance with the tracks and routes simplified.

    Raises:
        ValueError: If ``tolerance`` is not finite and positive.

    Example:
        >>> from gpx import read_gpx, simplify
        >>> gpx = read_gpx("path/to/file.gpx")
        >>> simplified = simplify(gpx, tolerance=10.0)

    """
    if not isfinite(tolerance) or tolerance <= 0:
        msg = f"tolerance must be finite and positive, got {tolerance}"
        raise ValueError(msg)

    new_rte = [
        replace(route, rtept=_ramer_douglas_peucker(route.rtept, tolerance))
        for route in gpx.rte
    ]
    new_trk = [
        replace(
            track,
            trkseg=[
                replace(segment, trkpt=_ramer_douglas_peucker(segment.trkpt, tolerance))
                for segment in track.trkseg
            ],
        )
        for track in gpx.trk
    ]

    return _refresh_bounds(replace(gpx, rte=new_rte, trk=new_trk))


def fill_missing_elevations(
    gpx: GPX, *, strategy: Literal["forward", "backward", "both"] = "forward"
) -> GPX:
    """Fill missing elevations within each route and each track segment.

    Standalone waypoints and paths with no known elevation stay unchanged.

    Args:
        gpx: The GPX instance to edit.
        strategy: Use the previous elevation (``"forward"``, the default) or
            the next elevation (``"backward"``). With ``"both"``, fill forward
            first, then use the first measurement for any leading gaps.

    Returns:
        A new GPX instance with missing elevations filled where possible.

    Raises:
        ValueError: If the strategy is unknown.

    Example:
        >>> from gpx import fill_missing_elevations, read_gpx
        >>> filled = fill_missing_elevations(read_gpx("path/to/file.gpx"))

    """
    if strategy not in ("forward", "backward", "both"):
        msg = "Fill strategy must be 'forward', 'backward' or 'both'"
        raise ValueError(msg)

    def fill_points(points: list[Waypoint]) -> list[Waypoint]:
        filled = points.copy()
        last = None
        if strategy == "both":
            last = next((p.ele for p in points if p.ele is not None), None)
        indices = range(len(points))
        if strategy == "backward":
            indices = indices[::-1]
        for i in indices:
            point = points[i]
            if point.ele is not None:
                last = point.ele
            elif last is not None:
                filled[i] = replace(point, ele=last)
        return filled

    new_rte = [replace(route, rtept=fill_points(route.rtept)) for route in gpx.rte]
    new_trk = [
        replace(
            track,
            trkseg=[
                replace(segment, trkpt=fill_points(segment.trkpt))
                for segment in track.trkseg
            ],
        )
        for track in gpx.trk
    ]
    return replace(gpx, rte=new_rte, trk=new_trk)


def smooth(
    gpx: GPX,
    *,
    window: int = 5,
    coordinates: bool = True,
    elevations: bool = True,
) -> GPX:
    """Smooth the tracks and routes of a GPX with a moving average.

    Applies a centered moving average to the coordinates and/or elevations
    of route points and track points, reducing GPS noise. The window
    shrinks symmetrically near the start and end of each route and track
    segment, so the first and last point are always left unchanged. Longitudes
    are unwrapped locally across the antimeridian before averaging. Points
    without elevation are skipped during elevation smoothing (and do not
    contribute to their neighbors' averages). Waypoints are left unchanged.

    Args:
        gpx: The GPX instance to smooth.
        window: The size of the moving average window (an odd integer of at
            least 3). Defaults to 5.
        coordinates: Whether to smooth the lat/lon coordinates. Defaults to
            True.
        elevations: Whether to smooth the elevations. Defaults to True.

    Returns:
        A new GPX instance with the tracks and routes smoothed.

    Raises:
        ValueError: If ``window`` is not an odd integer of at least 3.

    Example:
        >>> from gpx import read_gpx, smooth
        >>> gpx = read_gpx("path/to/file.gpx")
        >>> smoothed = smooth(gpx, window=5)

    """
    if window < 3 or window % 2 == 0:  # noqa: PLR2004
        msg = f"window must be an odd integer of at least 3, got {window}"
        raise ValueError(msg)
    half = window // 2
    half_circle = Decimal(180)
    full_circle = Decimal(360)

    def smooth_points(points: list[Waypoint]) -> list[Waypoint]:
        n = len(points)
        if n < 3:  # noqa: PLR2004
            return list(points)
        new_points: list[Waypoint] = []
        for i, point in enumerate(points):
            # Shrink the window symmetrically near the ends
            k = min(half, i, n - 1 - i)
            if k == 0:
                new_points.append(point)
                continue
            neighbors = points[i - k : i + k + 1]
            new_lat, new_lon = point.lat, point.lon
            if coordinates:
                new_lat = Latitude(str(_decimal_mean([p.lat for p in neighbors])))
                reference_lon = point.lon
                unwrapped_lons = [
                    reference_lon
                    + (p.lon - reference_lon + half_circle + full_circle) % full_circle
                    - half_circle
                    for p in neighbors
                ]
                mean_lon = _decimal_mean(unwrapped_lons)
                new_lon = Longitude(
                    str(
                        (mean_lon + half_circle + full_circle) % full_circle
                        - half_circle
                    )
                )
            new_ele = point.ele
            if elevations and point.ele is not None:
                ele_values = [ele for p in neighbors if (ele := p.ele) is not None]
                new_ele = _decimal_mean(ele_values)
            new_points.append(replace(point, lat=new_lat, lon=new_lon, ele=new_ele))
        return new_points

    new_rte = [replace(route, rtept=smooth_points(route.rtept)) for route in gpx.rte]
    new_trk = [
        replace(
            track,
            trkseg=[
                replace(segment, trkpt=smooth_points(segment.trkpt))
                for segment in track.trkseg
            ],
        )
        for track in gpx.trk
    ]

    return _refresh_bounds(replace(gpx, rte=new_rte, trk=new_trk))


def shift_time(gpx: GPX, delta: dt.timedelta) -> GPX:
    """Shift all point timestamps of a GPX by a time delta.

    The timestamps of all waypoints, route points and track points are
    shifted by ``delta``; points without a timestamp are left unchanged.
    This is useful for fixing timezone mistakes or GPS clock drift. The
    metadata timestamp (the file creation time) is not shifted.

    Args:
        gpx: The GPX instance to shift the timestamps of.
        delta: The time delta to shift by (may be negative).

    Returns:
        A new GPX instance with the timestamps shifted.

    Example:
        >>> import datetime as dt
        >>> from gpx import read_gpx, shift_time
        >>> gpx = read_gpx("path/to/file.gpx")
        >>> shifted = shift_time(gpx, dt.timedelta(hours=-2))

    """

    def shift_point(point: Waypoint) -> Waypoint:
        if point.time is None:
            return point
        return replace(point, time=point.time + delta)

    return _map_points(gpx, shift_point)


def strip_extensions(gpx: GPX) -> GPX:
    """Strip all extensions from a GPX.

    Removes the extension elements from the GPX itself, its metadata, and
    all waypoints, routes, route points, tracks, track segments and track
    points. This is useful for removing vendor-specific data (e.g. heart
    rate, cadence, temperature) for privacy or to reduce file size.

    Args:
        gpx: The GPX instance to strip the extensions from.

    Returns:
        A new GPX instance without extensions.

    Example:
        >>> from gpx import read_gpx, strip_extensions
        >>> gpx = read_gpx("path/to/file.gpx")
        >>> stripped = strip_extensions(gpx)

    """

    def strip_point(point: Waypoint) -> Waypoint:
        if point.extensions is None:
            return point
        return replace(point, extensions=None)

    stripped = _map_points(gpx, strip_point)

    new_metadata = (
        replace(stripped.metadata, extensions=None)
        if stripped.metadata is not None
        else None
    )
    new_rte = [replace(route, extensions=None) for route in stripped.rte]
    new_trk = [
        replace(
            track,
            extensions=None,
            trkseg=[replace(segment, extensions=None) for segment in track.trkseg],
        )
        for track in stripped.trk
    ]

    return replace(
        stripped, metadata=new_metadata, rte=new_rte, trk=new_trk, extensions=None
    )


def merge(gpxs: Iterable[GPX], *, creator: str | None = None) -> GPX:
    """Merge multiple GPX instances into one.

    The waypoints, routes and tracks of all instances are concatenated, in
    order, into a single new GPX instance.

    Args:
        gpxs: The GPX instances to merge.
        creator: The creator string for the merged GPX. Defaults to None
            (uses default).

    Returns:
        A new GPX instance with the merged contents.

    Example:
        >>> from gpx import merge, read_gpx
        >>> merged = merge([read_gpx("one.gpx"), read_gpx("two.gpx")])

    """
    merged_wpt: list[Waypoint] = []
    merged_rte: list[Route] = []
    merged_trk: list[Track] = []

    for gpx in gpxs:
        merged_wpt.extend(gpx.wpt)
        merged_rte.extend(gpx.rte)
        merged_trk.extend(gpx.trk)

    merged = GPX(wpt=merged_wpt, rte=merged_rte, trk=merged_trk)
    if creator is not None:
        merged = replace(merged, creator=creator)
    return merged
