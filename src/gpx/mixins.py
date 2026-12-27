"""This module provides mixin classes."""

from __future__ import annotations

import datetime as dt
from abc import abstractmethod
from dataclasses import dataclass
from decimal import Decimal
from functools import reduce
from itertools import accumulate, pairwise
from math import isfinite
from operator import add
from typing import TYPE_CHECKING, Any

from .utils import build_geo_feature
from .waypoint import Waypoint

if TYPE_CHECKING:
    from collections.abc import Iterator

    from .types import Latitude, Longitude
    from .waypoint import Waypoint


@dataclass(frozen=True, slots=True)
class LocationMatch:
    """A recorded point matching a location query.

    Args:
        point: The matching recorded point.
        distance: Distance from the query location in metres.
        cumulative_distance: Distance along the route or track in metres.
        progress: Fraction of the total distance covered, from 0 to 1. This is
            0 for a zero-length route or track.

    """

    point: Waypoint
    distance: float
    cumulative_distance: float
    progress: float


def _validate_location_limits(
    *,
    max_distance: float | None,
    min_cumulative_distance: float,
    max_cumulative_distance: float | None,
) -> None:
    """Validate the limits for a nearest-location query."""
    if max_distance is not None and (not isfinite(max_distance) or max_distance < 0):
        msg = f"max_distance must be finite and non-negative, got {max_distance}"
        raise ValueError(msg)
    if not isfinite(min_cumulative_distance) or min_cumulative_distance < 0:
        msg = (
            "min_cumulative_distance must be finite and non-negative, "
            f"got {min_cumulative_distance}"
        )
        raise ValueError(msg)
    if max_cumulative_distance is not None and (
        not isfinite(max_cumulative_distance)
        or max_cumulative_distance < min_cumulative_distance
    ):
        msg = (
            "max_cumulative_distance must be finite and at least "
            f"min_cumulative_distance, got {max_cumulative_distance}"
        )
        raise ValueError(msg)


class PointsMixin:
    """A mixin class to provide various statistics to an object's `points`.

    Implementing classes must provide ``_points``, returning a flat list of
    waypoints to aggregate over. The mixin intentionally does not define
    ``__iter__``, ``__getitem__`` or ``__len__`` — those depend on the
    semantics of the host class (e.g. ``Track`` iterates segments while
    ``Route`` / ``TrackSegment`` iterate points) and belong on the host.
    """

    @property
    @abstractmethod
    def _points(self) -> list[Waypoint]: ...

    @property
    def __geo_interface__(self) -> dict[str, Any]:
        """Return the route/track segment as a GeoJSON-like LineString geometry or Feature.

        Returns a Feature if any optional fields are set, otherwise returns
        a pure LineString geometry.

        Returns:
            A dictionary representing either a GeoJSON LineString geometry or Feature.

        """
        # Build LineString coordinates from all route/track segment points
        geometry: dict[str, Any] = {
            "type": "LineString",
            "coordinates": [
                [float(coordinate) for coordinate in point._coordinates]
                for point in self._points
            ],
        }
        if (bbox := self._bbox) is not None:
            geometry["bbox"] = bbox

        # Exclude geometry fields from properties
        return build_geo_feature(geometry, self, exclude_fields={"rtept", "trkpt"})

    @property
    def _bbox(self) -> list[float] | None:
        """The GeoJSON bounding box of the points, or None if there are no points.

        The bounding box is ``[min_lon, min_lat, max_lon, max_lat]``, extended
        with the minimum and maximum elevation when any point has an elevation.
        """
        if not self._points:
            return None
        min_lat, min_lon, max_lat, max_lon = (float(bound) for bound in self.bounds)
        elevations = self._eles
        if elevations:
            return [
                min_lon,
                min_lat,
                float(min(elevations)),
                max_lon,
                max_lat,
                float(max(elevations)),
            ]
        return [min_lon, min_lat, max_lon, max_lat]

    @property
    def bounds(self) -> tuple[Latitude, Longitude, Latitude, Longitude]:
        """The bounds of the route/track segment."""
        points = self._points
        return (
            min(point.lat for point in points),
            min(point.lon for point in points),
            max(point.lat for point in points),
            max(point.lon for point in points),
        )

    def _distance_steps(self) -> Iterator[float]:
        """Yield one distance per point, starting with zero for the first point."""
        points = self._points
        if points:
            yield 0.0
        for prev, point in pairwise(points):
            yield prev.distance_to(point)

    @property
    def total_distance(self) -> float:
        """The total distance (in metres), matching the cumulative endpoint."""
        return reduce(add, self._distance_steps(), 0.0)

    @property
    def cumulative_distances(self) -> list[float]:
        """The distance travelled in metres at each point, starting at zero.

        Empty routes, tracks and segments return an empty list. On a track,
        the first point of each new segment carries forward the distance
        reached in the previous segment, excluding the gap between them.
        """
        return list(accumulate(self._distance_steps()))

    def nearest_location(
        self,
        location: Waypoint,
        *,
        max_distance: float | None = None,
        min_cumulative_distance: float = 0.0,
        max_cumulative_distance: float | None = None,
    ) -> LocationMatch | None:
        """Find the nearest recorded point to a location.

        The search can be limited by distance from the query and by cumulative
        distance along the route or track. All distances are in metres. If
        multiple points are equally near, the first eligible point is returned.
        Track segment gaps do not contribute to cumulative distance or progress.

        Args:
            location: The location to match.
            max_distance: Maximum allowed distance from ``location``. Defaults
                to None (no limit).
            min_cumulative_distance: Minimum cumulative distance to search.
                Defaults to 0.
            max_cumulative_distance: Maximum cumulative distance to search.
                Defaults to None (no limit).

        Returns:
            The nearest eligible point and its progress, or None if the route or
            track is empty or no point satisfies the limits.

        Raises:
            ValueError: If a limit is negative or non-finite, or if
                ``max_cumulative_distance`` is less than
                ``min_cumulative_distance``.

        Example:
            >>> from gpx import Waypoint
            >>> query = Waypoint(lat=52.37, lon=4.89)
            >>> match = route.nearest_location(query, max_distance=500)
            >>> if match is not None:
            ...     print(f"{match.progress:.1%} of the route covered")

        """
        _validate_location_limits(
            max_distance=max_distance,
            min_cumulative_distance=min_cumulative_distance,
            max_cumulative_distance=max_cumulative_distance,
        )

        cumulative_distances = self.cumulative_distances
        if not cumulative_distances:
            return None
        total_distance = cumulative_distances[-1]
        best: LocationMatch | None = None
        for point, cumulative_distance in zip(
            self._points, cumulative_distances, strict=True
        ):
            if cumulative_distance < min_cumulative_distance:
                continue
            if (
                max_cumulative_distance is not None
                and cumulative_distance > max_cumulative_distance
            ):
                break
            distance = point.distance_to(location)
            if max_distance is not None and distance > max_distance:
                continue
            if best is None or distance < best.distance:
                best = LocationMatch(
                    point=point,
                    distance=distance,
                    cumulative_distance=cumulative_distance,
                    progress=(
                        cumulative_distance / total_distance
                        if total_distance > 0
                        else 0.0
                    ),
                )
        return best

    @property
    def total_duration(self) -> dt.timedelta:
        """The total duration."""
        points = self._points
        if len(points) < 2:  # noqa: PLR2004
            return dt.timedelta()
        return points[0].duration_to(points[-1])

    @property
    def moving_duration(self) -> dt.timedelta:
        """The moving duration.

        The moving duration is the total duration with a
        speed greater than 0.5 km/h.
        """
        duration = dt.timedelta()
        for prev, point in pairwise(self._points):
            if prev.speed_to(point) > 0.5 / 3.6:  # 0.5 km/h
                duration += prev.duration_to(point)
        return duration

    @property
    def avg_speed(self) -> float:
        """The average speed (in metres / second)."""
        return (
            self.total_distance / self.total_duration.total_seconds()
            if self.total_duration
            else 0.0
        )

    @property
    def avg_moving_speed(self) -> float:
        """The average moving speed (in metres / second)."""
        return (
            self.total_distance / self.moving_duration.total_seconds()
            if self.moving_duration
            else 0.0
        )

    @property
    def _speeds(self) -> list[float]:
        return [prev.speed_to(point) for prev, point in pairwise(self._points)]

    @property
    def max_speed(self) -> float:
        """The maximum speed (in metres / second)."""
        return max(self._speeds)

    @property
    def min_speed(self) -> float:
        """The minimum speed (in metres / second)."""
        return min(self._speeds)

    @property
    def speed_profile(self) -> list[tuple[dt.datetime, float]]:
        """The speed profile.

        The speed profile is a list of (timestamp, speed) tuples.
        """
        return [
            (prev.time, prev.speed_to(point))
            for prev, point in pairwise(self._points)
            if prev.time is not None
        ]

    @property
    def _points_with_ele(self) -> list[Waypoint]:
        return [point for point in self._points if point.ele is not None]

    @property
    def _eles(self) -> list[Decimal]:
        return [point.ele for point in self._points if point.ele is not None]

    @property
    def avg_elevation(self) -> Decimal:
        """The average elevation (in metres)."""
        return sum(self._eles, Decimal(0)) / len(self._eles)

    @property
    def max_elevation(self) -> Decimal:
        """The maximum elevation (in metres)."""
        return max(self._eles)

    @property
    def min_elevation(self) -> Decimal:
        """The minimum elevation (in metres)."""
        return min(self._eles)

    @property
    def diff_elevation(self) -> Decimal:
        """The difference in elevation (in metres)."""
        return self.max_elevation - self.min_elevation

    @property
    def _gains(self) -> list[Decimal]:
        return [prev.gain_to(point) for prev, point in pairwise(self._points_with_ele)]

    @property
    def total_ascent(self) -> Decimal:
        """The total ascent (in metres)."""
        return sum((gain for gain in self._gains if gain > 0), Decimal(0))

    @property
    def total_descent(self) -> Decimal:
        """The total descent (in metres)."""
        return -sum((gain for gain in self._gains if gain < 0), Decimal(0))

    @property
    def elevation_profile(self) -> list[tuple[float, Decimal]]:
        """The elevation profile.

        The elevation profile is a list of (distance, elevation) tuples.
        """
        points = self._points_with_ele
        if not points:
            return []
        profile: list[tuple[float, Decimal]] = []
        distance = 0.0
        if points[0].ele is not None:
            profile.append((distance, points[0].ele))
        for prev, point in pairwise(points):
            if point.ele is not None:
                distance += prev.distance_to(point)
                profile.append((distance, point.ele))
        return profile
